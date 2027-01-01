# Route B Track A Transcription & Engraving Upgrade Implementation Plan (v2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade Track A piano transcription and engraving (zero new ML models, zero new pip packages) with a harmonic-metric ghost-note denoiser, multi-cue `6/8` detection, tempo-normalized rolled-chord folding, local beat triplets, exact-`Fraction` Bounded-Beam sustained-note hand splitting, and `<pedal>` + `<dynamics>` engraving, while keeping Route A (`pianosheet/simplify.py`) strictly isolated.

**Architecture:** Keep the global `SLOTS_PER_BEAT = 4` grid and propagate exact `Fraction` start/end times (`exact_start_ql`, `exact_end_ql`) plus rolled-chord metadata end-to-end through `ScoreNote` -> `hand_split.py` -> `NoteFragment` -> `engrave.py`. Keep `engrave.py` under 800 lines by placing pedal/dynamics/XML-integrity helpers in a new focused module `pianosheet/engrave_markup.py`. Gate every shared-function upgrade behind default-off opt-in flags enabled explicitly only by `pianosheet/track_a.py`, so `simplify.py` remains untouched and `SOLO_ALGO_VERSION` stays `2`.

**Tech Stack:** Python 3.11 (`.venv`), `numpy`, `music21 10.5.2`, `pretty_midi`, stdlib (`fractions`, `xml.etree.ElementTree`, `warnings`, `statistics`); zero `scipy`, zero new pip packages.

**Spec:** [2026-12-29-route-b-transcription-engraving-design.md](file:///d:/Code/PianoSheet/Docs/superpowers/specs/2026-12-29-route-b-transcription-engraving-design.md) (v3)

## Global Constraints

- Environment: existing `.venv` (Python 3.11); run commands with `.\.venv\Scripts\python.exe`.
- Dependencies: stdlib, `numpy`, `librosa`, `soundfile`, `music21 10.5.2`, `pretty_midi` only — **no `scipy`**, no new pip packages.
- Module hygiene: every new or modified module stays `< 800` lines; deterministic outputs.
- Route A isolation: `pianosheet/simplify.py` stays untouched; `SOLO_ALGO_VERSION` stays `2`; all shared-function flags default to legacy behavior.
- Versioning: `pianosheet/track_a.py` defines `TRACK_A_ALGO_VERSION = 2` and writes `report.json["algo_version"]`.
- Hard gates: `playability_violations == 0` (exact `Fraction` intervals), `verify_roundtrip["ok"] is True` (staff + onset + duration + multi-tempo integration), zero `MusicXMLWarning` on `converter.parse` (empirically verified for balanced `<direction><direction-type><pedal .../></direction-type><staff>2</staff></direction>`), objective metrics + PDF visual spot-check.
- Local Basalt delegation: when implementing standalone modules/tests, follow `basalt-collaboration.md` if `http://127.0.0.1:8888/v1/status` is up (stay sticky on `mistral5`, one large file per request, `reasoning_effort: "low"`, `reasoning_budget_tokens: 2048`, `max_tokens: 32768`).
- Branch: create and work on `feat/route-b-transcription-engraving` branched from `main` (`2cfc1eb`). Do not commit untracked `Docs/superpowers/*` or `research/*`.

## Review Focus

1. **Exact-Fraction triplet cross-hand overlap** — A triplet note at `[Fraction(1, 3), Fraction(2, 3))` next to a representable LH triplet note at `[Fraction(2, 3), Fraction(1, 1))` (with `tuplet_*` fields set) must NOT falsely overlap in `check_playability`, while `[Fraction(1, 2), Fraction(1, 1))` MUST be flagged as `"cross_hands"`. (Pinned in **Task 1**.)
2. **Short-note fast `6/4` mistaken for `6/8`** — A `6/4` passage at 200 BPM (`med_ibi = 0.30s`) with `2+2+2` (beats 0, 2, 4) accents AND short `note_durs_s = [0.30]` must stay `6/4` (24 slots/bar, `bpm = 200`), not be misclassified as `6/8`. (Pinned in **Task 3**.)
3. **Rolled-chord span vs step rejection & single-note `<arpeggiate>` cleanup** — A rolled chord whose consecutive gaps pass `<= rolled_step_thresh` but total sweep exceeds `rolled_span_max` must NOT be folded; and a wide (`13..16` semitones) rolled chord forced to split leaving 1 note on one staff must clear `arpeggiate=False` on that side so `ArpeggioMark` is never attached to a single `Note`. (Pinned in **Task 3**, **Task 4**, and **Task 5**.)
4. **Long sustained bass note (> 12 onset groups) & exact-`Fraction` beam state** — A bass note held across 15 subsequent onset groups must remain in `active_lh` (keyed by exact `Fraction` `exact_end_ql`, no lookback cap) and trigger `>=` cross-hand avoidance. (Pinned in **Task 4**.)
5. **Default-arg Route A isolation + real-song regression** — Calling shared functions with default args preserves legacy behavior, and running Route A on `adele-someone-like-you` (`solo_standard`) matches pre-Route-B note counts/metrics with zero fallback. (Pinned in **Task 6**.)

---

### Task 1: `ScoreNote` exact-time fields, `check_playability` Fraction intervals, & `transkun_adapter` `pedal_intervals`

**Files:**
- Modify: `pianosheet/common.py:300-345`
- Modify: `pianosheet/arrange.py:342-400`
- Modify: `pianosheet/transkun_adapter.py:160-180`
- Create: `pianosheet/selftest_route_b.py`

**Interfaces:**
- Produces on `ScoreNote` (`pianosheet/common.py`):
  - Optional fields: `arpeggiate: bool = False`, `arpeggiate_dir: str | None = None`, `rolled_group_id: int | None = None`, `tuplet_beat_slot: int | None = None`, `tuplet_sub_on: int | None = None`, `tuplet_sub_dur: int | None = None`, `tuplet_ratio: tuple[int, int] | None = None`
  - Properties: `exact_start_ql -> Fraction`, `exact_end_ql -> Fraction`, `quarter_length -> float` (`float(self.exact_end_ql - self.exact_start_ql)`)
  - Isomorphism invariant: when `tuplet_ratio is None`, `exact_start_ql == Fraction(slot_on, SLOTS_PER_BEAT)` and `exact_end_ql == Fraction(slot_off, SLOTS_PER_BEAT)` exactly, guaranteeing zero behavioral change for all legacy/Route A notes.
- Produces in `arrange.py`: `check_playability` using `[n.exact_start_ql, n.exact_end_ql)` for `non_positive_dur`, simultaneous count, span, and `cross_hands`.
- Produces in `transkun_adapter.py`: `load_transkun_notes(...) -> tuple[list[dict], dict]` where `stats["pedal_intervals"]` is `list[list[float]]`.

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_route_b.py`**

Create `pianosheet/selftest_route_b.py` with runner (`run_self_test() -> int` supporting `python -m pianosheet.selftest_route_b`) and:
- `test_score_note_exact_fraction_fields()`: assert default values of all 7 fields, assert `ScoreNote(1, 3, 60, "RH", tuplet_beat_slot=0, tuplet_sub_on=1, tuplet_sub_dur=1, tuplet_ratio=(3, 2))` has `exact_start_ql == Fraction(1, 3)`, `exact_end_ql == Fraction(2, 3)`, `abs(quarter_length - 1/3) < 1e-9`; assert non-tuplet `ScoreNote(1, 3, 60, "RH")` has `exact_start_ql == Fraction(1, 4)` and `exact_end_ql == Fraction(3, 4)`.
- `test_check_playability_exact_fraction_overlap()` (Review Focus #1):
  - RH triplet `[1/3, 2/3)`: `ScoreNote(1, 3, 60, "RH", tuplet_beat_slot=0, tuplet_sub_on=1, tuplet_sub_dur=1, tuplet_ratio=(3, 2))`
  - Adjacent representable LH triplet `[2/3, 1)`: `ScoreNote(3, 4, 60, "LH", tuplet_beat_slot=0, tuplet_sub_on=2, tuplet_sub_dur=1, tuplet_ratio=(3, 2))` -> assert `check_playability == []` (no false overlap).
  - Overlapping LH note `[1/2, 1)`: `ScoreNote(2, 4, 60, "LH")` -> assert `"cross_hands"` is reported.
- `test_transkun_pedal_intervals_in_stats()`: write a temp MIDI via `pretty_midi` with CC64 down (`0.2s`, val=127) / up (`1.5s`, val=0), call `load_transkun_notes`, assert `"pedal_intervals"` is in `stats` and equals `[[0.2, 1.5]]` (within `0.02s`).

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_route_b`
Expected: FAIL (`TypeError` on new `ScoreNote` kwargs / missing `pedal_intervals`).

- [ ] **Step 3: Implement `ScoreNote` extensions in `pianosheet/common.py`**

Import `Fraction` from `fractions`. Add the 7 optional default fields and `exact_start_ql` / `exact_end_ql` / updated `quarter_length` properties per spec §4.

- [ ] **Step 4: Update `check_playability` in `pianosheet/arrange.py`**

Use `n.exact_start_ql` and `n.exact_end_ql` (`Fraction`) for `non_positive_dur`, simultaneous count/span (at each distinct `exact_start_ql`), and `cross_hands` (`r_on < ln.exact_end_ql and ln.exact_start_ql < r_off and r_min <= ln.midi`, grouping RH by `(n.exact_start_ql, n.voice)`). Keep `"slot": n.slot_on` in violation dicts.

- [ ] **Step 5: Expose `stats["pedal_intervals"]` in `pianosheet/transkun_adapter.py`**

Add `"pedal_intervals": [[round(s, 4), round(e, 4)] for s, e in pedal_intervals]` to `stats`. Keep 2-tuple return and default filter args (`min_velocity=20, min_dur_s=0.045`) unchanged.

- [ ] **Step 6: Run tests to verify pass**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_route_b; .\.venv\Scripts\python.exe -m pianosheet.selftest; .\.venv\Scripts\python.exe -m pianosheet.selftest_a`
Expected: all PASS, exit code 0.

- [ ] **Step 7: Commit**

```bash
git add pianosheet/common.py pianosheet/arrange.py pianosheet/transkun_adapter.py pianosheet/selftest_route_b.py
git commit -m "feat(route-b): add ScoreNote exact Fraction fields, playability check, and CC64 pedal_intervals"
```

---

### Task 2: Pillar 1 — Harmonic-Metric Ghost-Note Denoiser (`pianosheet/piano_denoise.py`)

**Files:**
- Create: `pianosheet/piano_denoise.py` (`< 400` lines)
- Modify: `pianosheet/selftest_route_b.py`

**Interfaces:**
- Consumes: `MeasureInfo`, `ChordEvent` from `pianosheet/common.py`.
- Produces: `denoise_piano_notes(raw_notes: list[dict], measures: list[MeasureInfo], key_tonic: str, key_mode: str, chords: list[ChordEvent] | None = None, sep_mode: str = "piano") -> tuple[list[dict], dict]`
  - Returned `stats` keys: `input_notes`, `kept_notes`, `dropped_total`, `dropped_low_conf`, `dropped_chromatic_weak`, `exempted_melody`, `exempted_passing`, `sep_mode`.

- [ ] **Step 1: Write failing synthetic ground-truth benchmark tests in `pianosheet/selftest_route_b.py`**

Add `test_denoise_synthetic_ground_truth()`:
- Deterministic 4-bar C-major fixture (`120 BPM`, `4/4`, `C–Am–F–G` `ChordEvent`s) with labeled: ~30 normal chord/scale true notes, 4 soft top-voice melody notes (`midi=72..76`, `vel=30..36`, `dur=0.20s`), 4 stepwise passing tones (`±1`/`±2` semitones between kept neighbors within `<= 0.35s`, `vel=26..34`, `dur=0.10s`), and 16 weak off-grid short chromatic/non-chord ghost notes (`vel=10..28`, `dur=0.03..0.09s`).
- Assert `sep_mode="piano"`: `ghost_precision >= 0.85`, `ghost_recall >= 0.80`, `true_false_drop_rate <= 0.02`, `soft_melody_retention == 1.0`, `passing_tone_retention == 1.0`.
- Assert `sep_mode="none"`: `true_false_drop_rate <= 0.005`, `soft_melody_retention == 1.0`, `passing_tone_retention == 1.0`, weak in-key ornament (`vel=24, dur=0.10s`) preserved.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_route_b`
Expected: FAIL (`ModuleNotFoundError: No module named 'pianosheet.piano_denoise'`).

- [ ] **Step 3: Implement `pianosheet/piano_denoise.py`**

Implement `denoise_piano_notes` per spec §5.1 (stdlib + `numpy`, zero `scipy`, `< 400` lines): percentile velocity $\tilde{v}$, log-duration $\tilde{d}$, metric proximity $m_{\text{grid}}$ to `{0, 0.25, 0.5, 0.75}` or `{0, 1/3, 2/3}`, harmonic score `h in {1.0, 0.65, 0.25}`, confidence `C = 0.40 * v_tilde + 0.25 * d_tilde + 0.20 * m_grid + 0.15 * h`, mode thresholds, and mandatory top-voice melody + stepwise passing-tone exemptions.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_route_b`
Expected: PASS with printed precision/recall/false-drop metrics.

- [ ] **Step 5: Commit**

```bash
git add pianosheet/piano_denoise.py pianosheet/selftest_route_b.py
git commit -m "feat(route-b): add harmonic-metric ghost-note denoiser with melody/passing exemptions"
```

---

### Task 3: Pillar 2 — Multi-cue `6/8` detection, tempo-normalized rolled-chord folding, & local beat triplets

**Files:**
- Modify: `pianosheet/piano_quantize.py:60-322`
- Modify: `pianosheet/selftest_route_b.py`

**Interfaces:**
- Produces in `pianosheet/piano_quantize.py`:
  - `build_measures_from_beats(beats, downbeats, end_s, note_onsets_s: list[float] | None = None, enable_compound_6_8: bool = False) -> tuple[list[MeasureInfo], float, int, int, str]`
  - `build_measures_for_track_a(..., enable_compound_6_8: bool = False)` (extracts `note_onsets_s` from `raw_notes`, forwards flag; honors explicit SS2 `6/8` meter when present)
  - `quantize_piano_notes(raw_notes, measures, max_polyphony_per_onset=8, max_dur_bars=2, enable_rolled_chords: bool = False, enable_local_triplets: bool = False) -> tuple[list[ScoreNote], dict]`
    - Adds `rolled_chords`, `rolled_notes`, `triplet_beats`, `triplet_notes` to returned `stats`.

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_route_b.py`**

Add 3 tests:
- `test_compound_6_8_vs_fast_6_4()` (Review Focus #2):
  1. True `6/8`: `beats` spaced `0.30s`, `downbeats` every 6 beats, `note_onsets_s` strongly on beats `0` and `3` (`>= 12` notes total) -> `(m_num, m_den) == (6, 8)`, `total_slots == 12`, `abs(bpm - 100.0) <= 0.5`, `abs(measures[0].local_bpm - 100.0) <= 1.0`.
  2. Short-note fast `6/4` counterexample (Review Focus #2): `beats` spaced `0.30s` (200 BPM), `downbeats` every 6 beats, `note_onsets_s` strongly on beats `0, 2, 4` AND short durations `0.30s` -> MUST stay `(m_num, m_den) == (6, 4)`, `total_slots == 24`, `abs(bpm - 200.0) <= 0.5`.
  3. Default flag (`enable_compound_6_8=False`) on the true `6/8` input -> `(m_num, m_den) == (6, 4)`.
- `test_rolled_chord_folding_thresholds()` (Review Focus #3):
  1. Valid ascending 4-note chord `[48, 55, 60, 64]` at `0.00, 0.03, 0.06, 0.09s` with **unequal** releases `0.90, 0.70, 0.80, 0.60s` at 120 BPM (`rolled_step_thresh=0.080s`, `rolled_span_max=0.225s`) -> all 4 share identical `(slot_on, slot_off)` with `slot_off` unified to the **earliest** release (`min`), `arpeggiate is True`, `arpeggiate_dir == "normal"`, same `rolled_group_id`, `stats["rolled_chords"] == 1`.
  2. Step-gap rejection: `[48, 55, 60, 64]` at `0.00, 0.14, 0.28, 0.42s` (all ending `1.0s`) -> NOT folded (`stats["rolled_chords"] == 0`).
  3. Total-span rejection (consecutive gaps pass `0.06s <= 0.080s`, total span exceeds `0.225s`): 5-note `[48, 52, 55, 60, 64]` at `0.00, 0.06, 0.12, 0.18, 0.24s` (all ending `1.0s`, span `0.24s > 0.225s`) -> NOT folded (`stats["rolled_chords"] == 0`).
  4. Default flag (`enable_rolled_chords=False`) -> NOT folded.
- `test_local_beat_triplets_and_cross_beat_guard()`:
  1. Beat 0 at 120 BPM (`0.00..0.50s`) with 3 notes at `0.00, 0.167, 0.333s` (dur `0.15s`) -> `tuplet_ratio == (3, 2)`, `tuplet_beat_slot == 0`, `tuplet_sub_on` `[0, 1, 2]`, `tuplet_sub_dur == 1`, `stats["triplet_beats"] == 1`.
  2. Beat 1 with a sustained note (`dur = 0.80s > 1.25 * 0.50s`) -> cross-beat guard rejects triplet mode (`tuplet_ratio is None`).
  3. Default flag (`enable_local_triplets=False`) -> `stats["triplet_beats"] == 0`.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_route_b`
Expected: FAIL (`TypeError` on `enable_compound_6_8`).

- [ ] **Step 3: Implement strict multi-cue `6/8` in `build_measures_from_beats` and `build_measures_for_track_a`**

When `enable_compound_6_8` and `cand_ts == 6` and `med_ibi <= 0.38` and `note_onsets_s` provides `>= 6` notes inside full 6-beat bars:
- Build 6-bin beat-position histogram `c[0..5]`.
- Set `meter_den = 8` and `bpm = max(30.0, min(260.0, round(30.0 / med_ibi, 1)))` **only if** `(c[0] + c[3]) / 2.0 > 1.25 * (c[0] + c[2] + c[4]) / 3.0` AND `c[3] > c[2]` AND `c[3] > c[4]`. (No `OR median_dur` fallback.)
- Update all 4 slot calculation sites: `slots_per_beat_unit = 2 if meter_den == 8 else SLOTS_PER_BEAT`, `bar_slots = meter_num * slots_per_beat_unit`, `pickup_slots = max(1, pickup_beats * slots_per_beat_unit)`, `MeasureInfo(..., meter_den=meter_den)` + return `meter_den`.

- [ ] **Step 4: Implement rolled-chord folding (both AND time thresholds) and local beat triplets in `quantize_piano_notes`**

- `_fold_rolled_chords`: enforce ALL 5 AND conditions: `len >= 3`, pitch span `<= 16`, **every** `notes[j + 1]["start_s"] - notes[j]["start_s"] <= rolled_step_thresh`, **total** `notes[-1]["start_s"] - notes[0]["start_s"] <= rolled_span_max`, strict monotonic pitch, overlap/release gap `<= 0.10s`. Assign unique `rolled_group_id`, align `start_s`, and after slot mapping unify `slot_off = max(slot_on + 1, min(n.slot_off for n in group))` per `rolled_group_id`.
- `_detect_and_quantize_beat_triplets`: quarter-note-beat meters only (`4/4`, `3/4`, `2/4`; skip `6/8`), cross-beat guard (`dur > 1.25 * T_beat` rejects beat), `>= 2` distinct onsets (`> 0.04` beat apart), `>= 1` within `0.12` beats of `1/3` or `2/3`, `mse_3 < 0.45 * mse_4`, `max_err_3 <= 0.10` beats, `tuplet_sub_on + tuplet_sub_dur <= 3`, plus approximate integer `slot_on`/`slot_off`.
- Preserve all 7 new fields across dedup and same-pitch truncation.

- [ ] **Step 5: Run tests to verify pass**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_route_b; .\.venv\Scripts\python.exe -m pianosheet.selftest_a`
Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add pianosheet/piano_quantize.py pianosheet/selftest_route_b.py
git commit -m "feat(route-b): add multi-cue 6/8 meter, rolled-chord folding, and local beat triplets"
```

---

### Task 4: Pillar 3 — Exact-`Fraction` Bounded-Beam Search, rolled-group hard invariants, triplet freeze, & `enable_pedal_bridge`

**Files:**
- Modify: `pianosheet/hand_split.py:115-458`
- Modify: `pianosheet/selftest_route_b.py`

**Interfaces:**
- Produces in `pianosheet/hand_split.py`:
  - `allocate_two_voices_per_hand(notes, measures=None, enable_pedal_bridge: bool = True) -> tuple[list[ScoreNote], dict]`
  - `split_hands_dp(notes, key_tonic, key_mode, measures=None, enable_sustained_memory: bool = False, enable_pedal_bridge: bool = True) -> tuple[list[ScoreNote], dict]`
    - Preserves all 7 new `ScoreNote` fields.

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_route_b.py`**

Add 4 tests:
- `test_beam_sustained_bass_over_12_onsets()` (Review Focus #4): LH sustained bass `C2` (`36`, `slot_on=0, slot_off=32`), followed by 14 short RH onsets across slots `2..28`, plus a candidate note at `slot_on=28` (`36`/`38`) -> `split_hands_dp(..., enable_sustained_memory=True)` keeps `check_playability == []`. Also test a triplet note held across `Fraction(2, 3)` inside `active_lh`/`active_rh` so exact `Fraction` state is exercised.
- `test_rolled_group_same_voice_and_split_cleanup()` (Review Focus #3): a narrow 3-note rolled chord (`[60, 64, 67]`, `rolled_group_id=2`) stays together on **one staff and one voice** with `arpeggiate=True`; a wide 4-note rolled chord (`[48, 52, 60, 64]`, `rolled_group_id=1`) split across LH/RH clears `arpeggiate=False` and `arpeggiate_dir=None` on any `(staff, voice, exact_start_ql, exact_end_ql)` group with `< 2` notes.
- `test_triplet_freeze_and_trim_consistency()`: pass a triplet beat (`tuplet_ratio=(3, 2)`, `pedal_slot_off=12`) into `allocate_two_voices_per_hand(..., enable_pedal_bridge=True)` -> unchanged duration and single voice. Also verify that if post-beam `trimmed_cross` MUST trim a triplet note, `tuplet_ratio` is cleared to `None` so metadata and `slot_off` never diverge.
- `test_disable_pedal_bridge_flag()`: non-triplet note with `slot_off=2, pedal_slot_off=8` into `allocate_two_voices_per_hand(..., enable_pedal_bridge=False)` -> `slot_off == 2`, `stats["pedal_extended"] == 0`.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_route_b`
Expected: FAIL (`TypeError` on `enable_sustained_memory`).

- [ ] **Step 3: Implement exact-`Fraction` Bounded-Beam Search & hard invariants in `pianosheet/hand_split.py`**

- Copy all 7 new `ScoreNote` fields when reconstructing LH/RH notes.
- `enable_sustained_memory=False`: keep existing DP path untouched.
- `enable_sustained_memory=True`: Bounded-Beam Search (`BEAM_WIDTH = 8`):
  - Group clusters by `nt.exact_start_ql` (`Fraction`).
  - Beam state: `(cum_cost, cand_idx, active_lh, active_rh, parent_beam_idx)` where `active_lh`/`active_rh` are `frozenset[tuple[int, Fraction]]` `(midi, exact_end_ql)`, filtered to `end_ql > cur_start_ql` (no lookback cap).
  - Add sustained span penalty (`+3.5 * (span - 12)`), sustained cross penalty (`+6.0 * (max_lh - min_rh + 1)` when `max_lh >= min_rh`), sustained poly penalty (`+4.0 * (len - 5)`), and rolled-group split penalty (`+10.0` for `len <= 5`, span `<= 12`).
- In `allocate_two_voices_per_hand`:
  - Skip Pass 1 pedal extension when `not enable_pedal_bridge` OR `nt.tuplet_ratio == (3, 2)`.
  - Freeze `tuplet_ratio == (3, 2)` notes against Pass 2 duration mutation and keep each `tuplet_beat_slot` in a single voice.
  - Keep notes sharing `(staff, rolled_group_id)` in the **same voice** as an indivisible unit.
- In post-beam `trimmed_cross` loop (checking `exact_start_ql`/`exact_end_ql`): trim non-tuplet notes first; if a tuplet note must be trimmed, clear `tuplet_ratio = None` and update `slot_off` consistently.
- Final cleanup pass: for every `(staff, voice, exact_start_ql, exact_end_ql, rolled_group_id)` group with `< 2` notes, clear `arpeggiate = False` and `arpeggiate_dir = None`.
- Keep `pianosheet/hand_split.py` `< 800` lines.

- [ ] **Step 4: Run tests to verify pass**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_route_b; .\.venv\Scripts\python.exe -m pianosheet.selftest_a`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add pianosheet/hand_split.py pianosheet/selftest_route_b.py
git commit -m "feat(route-b): add exact-Fraction bounded-beam split, rolled-group invariants, and triplet freeze"
```

---

### Task 5: Pillar 4 — Split `engrave_markup.py`, exact-`Fraction` `engrave.py`, staff-aware + multi-tempo `verify_roundtrip`

**Files:**
- Create: `pianosheet/engrave_markup.py` (`< 350` lines)
- Modify: `pianosheet/engrave.py` (keep `< 780` lines)
- Modify: `pianosheet/selftest_route_b.py`

**Interfaces:**
- Produces in `pianosheet/engrave_markup.py`:
  - `normalize_pedal_events(pedal_intervals, measures) -> list[dict]` (`{"measure_index": int, "offset_ql": float, "pedal_type": "start"|"change"|"stop"}`)
  - `derive_velocity_dynamics(hand_notes, measures) -> list[tuple[int, str]]` (enabled only when `p90 - p10 >= 25`)
  - `inject_pedal_directions_xml(xml_path: Path, pedal_events: list[dict]) -> int` (inserts balanced `<direction placement="below"><direction-type><pedal type="..." line="yes" sign="yes"/></direction-type><staff>2</staff></direction>` at exact musical cursor position in 1-based `<measure number="m_idx + 1">` inside the **single piano `<part>`**)
  - `inject_pedal_cc64_midi(mid_path: Path, pedal_events: list[dict], measures: list[MeasureInfo]) -> int` (writes matching CC64 events into `.piano.mid` so XML/WAV/MIDI share pedal semantics)
  - `verify_route_b_xml_integrity(xml_path: Path, expect_pedal=False, expect_dynamics=False, expect_tuplet=False, expect_arpeggiate=False) -> dict` (checks XML tags, `<staff>2</staff>` on `<pedal>`, and zero `MusicXMLWarning` on `converter.parse`)
- Produces in `pianosheet/engrave.py`:
  - `NoteFragment` storing `start_ql: Fraction`, `end_ql: Fraction` + the 7 new optional fields.
  - `build_piano_solo_score(bp, piano_notes, emit_section_dynamics: bool = False, velocity_dynamics: list[tuple[int, str]] | None = None)`.
  - `verify_roundtrip(xml_path, mid_path, logical_notes, bpm, measures: list[MeasureInfo] | None = None)` comparing **staff-aware** `(staff, round(float(start_ql), 4), round(float(dur_ql), 4), midi)` Counter and integrating `want_dur_s` across parsed `MetronomeMark` tempo segments (falling back to `bpm`).

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_route_b.py`**

Add 4 tests:
- `test_engrave_triplet_and_arpeggiate_roundtrip()`: 2-measure 4/4 score with beat-0 RH triplet `[60, 62, 64]`, beat-1 ascending rolled chord `[55, 59, 62]`, and single non-arpeggiated note -> `verify_roundtrip(...)["ok"] is True`, `verify_route_b_xml_integrity(..., expect_tuplet=True, expect_arpeggiate=True)["ok"] is True`, `<arpeggiate` only on multi-note chord.
- `test_engrave_pedal_cursor_staff2_midi_and_zero_warnings()`: `normalize_pedal_events` (drops `< 0.5` beats, merges `< 0.25`-beat gaps to `"change"`, splits `> 2`-bar spans), `inject_pedal_directions_xml` inserts at exact cursor position (NOT appended at measure end) inside 1-based `<measure>` of the single `<part>` with `<staff>2</staff>`, `inject_pedal_cc64_midi` writes CC64 to `.mid`, and `verify_route_b_xml_integrity(..., expect_pedal=True)["warnings"] == []`.
- `test_engrave_section_and_velocity_dynamics()`: section mapping (`Verse` -> `mp`, `Chorus` -> `f`, deduped); `derive_velocity_dynamics` empty when `p90 - p10 < 25` and populated when `>= 25`; `verify_route_b_xml_integrity(..., expect_dynamics=True)["ok"] is True`.
- `test_verify_roundtrip_staff_onset_and_multi_tempo()`:
  1. Multi-tempo synced score (`build_synced_playback_score` with 120 BPM bar 1, 90 BPM bar 2) -> `verify_roundtrip(...)["ok"] is True`.
  2. Mutate one note's onset by 1 beat -> `verify_roundtrip` returns `ok is False`.
  3. Swap one note from `RH` to `LH` (same midi, onset, duration) -> `verify_roundtrip` returns `ok is False`.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_route_b`
Expected: FAIL (`ModuleNotFoundError: No module named 'pianosheet.engrave_markup'`).

- [ ] **Step 3: Create `pianosheet/engrave_markup.py` (`< 350` lines)**

Implement `normalize_pedal_events`, `derive_velocity_dynamics`, `inject_pedal_directions_xml` (tracking `<divisions>` and running musical cursor across `<note>`/`<backup>`/`<forward>` to insert `<direction>` at the exact element index in 1-based `<measure>` with `<staff>2</staff>`), `inject_pedal_cc64_midi`, and `verify_route_b_xml_integrity` (capturing `warnings.catch_warnings(record=True)` around `converter.parse`).

- [ ] **Step 4: Update `pianosheet/engrave.py` (keep `< 780` lines)**

- Rewrite `_split_notes_across_measures` and `_emit_single_voice` to use exact `Fraction` (`start_ql`, `end_ql`, `cur`, rest lengths, offsets) end-to-end; clear `tuplet_ratio = None` defensively if a tuplet note ever crosses a barline.
- Attach `expressions.ArpeggioMark(dir)` in `_make_m21_element` only when `len(ordered) >= 2` and `arpeggiate=True`.
- Add `emit_section_dynamics: bool = False, velocity_dynamics: list[tuple[int, str]] | None = None` to `build_piano_solo_score`.
- Update `_extract_merged_part_notes` to return staff-tagged entries (`"RH"`, `"LH"`, or `"Vocal"` from `staff` / part name) and update `verify_roundtrip` to compare `(staff, round(float(start_ql), 4), round(float(dur_ql), 4), midi)` Counter and integrate `want_dur_s` across parsed `MetronomeMark` tempo segments.

- [ ] **Step 5: Run tests to verify pass**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_route_b; .\.venv\Scripts\python.exe -m pianosheet.selftest; .\.venv\Scripts\python.exe -m pianosheet.selftest_a; .\.venv\Scripts\python.exe -m pianosheet.selftest_solo`
Expected: all PASS. Also verify `engrave.py < 800` lines and `engrave_markup.py < 350` lines.

- [ ] **Step 6: Commit**

```bash
git add pianosheet/engrave_markup.py pianosheet/engrave.py pianosheet/selftest_route_b.py
git commit -m "feat(route-b): add engrave_markup, exact-Fraction engraving, staff-2 pedals, CC64 MIDI, and staff-aware roundtrip"
```

---

### Task 6: `track_a.py` integration, Route A isolation + regression check, full suite, & 4-song Track A benchmark

**Files:**
- Modify: `pianosheet/track_a.py`
- Modify: `pianosheet/selftest_route_b.py`

**Interfaces:**
- Consumes: `denoise_piano_notes` (Task 2), `build_measures_for_track_a(..., enable_compound_6_8=True)` & `quantize_piano_notes(..., enable_rolled_chords=True, enable_local_triplets=True)` (Task 3), `split_hands_dp(..., enable_sustained_memory=True, enable_pedal_bridge=...)` (Task 4), `normalize_pedal_events`, `derive_velocity_dynamics`, `inject_pedal_directions_xml`, `inject_pedal_cc64_midi`, `verify_route_b_xml_integrity`, `build_piano_solo_score(..., emit_section_dynamics=..., velocity_dynamics=...)`, `verify_roundtrip` (Task 5).
- Produces: `TRACK_A_ALGO_VERSION = 2` in `pianosheet/track_a.py`.
- Exact function contract:
  - `process_song(...)`: computes `eff_min_vel = 8 if min_velocity is None else min_velocity`, `eff_min_dur = 0.025 if min_velocity is None else 0.045`, calls `load_transkun_notes(raw_mid, min_velocity=eff_min_vel, min_dur_s=eff_min_dur)`, passes `enable_compound_6_8=True` to `build_measures_for_track_a`, and passes `raw_notes` + `transkun_stats` (containing `"pedal_intervals"`) to `build_track_a_from_notes`.
  - `build_track_a_from_notes(...)` (keeps existing signature!): runs `denoise_piano_notes(...)`; if `grid_source != "sheetsage2"` and `denoise_stats["dropped_total"] > 0`, re-estimates key via `estimate_key_from_notes(denoised_notes)`; runs `quantize_piano_notes(..., enable_rolled_chords=True, enable_local_triplets=True)`; computes `pedal_events = normalize_pedal_events(transkun_stats.get("pedal_intervals", []), bp.measures)`; runs `split_hands_dp(..., enable_sustained_memory=True, enable_pedal_bridge=(len(pedal_events) == 0))`; exports XML/MIDI; injects `<pedal>` XML + CC64 MIDI when `pedal_events` is non-empty; runs `verify_roundtrip` + `verify_route_b_xml_integrity`.

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_route_b.py`**

Add 3 tests:
- `test_route_a_default_arg_isolation()` (Review Focus #5): run `build_measures_from_beats`, `quantize_piano_notes`, `split_hands_dp`, and `build_piano_solo_score` with default args on a combined `6/8` + rolled-chord + triplet + sustained-bass + CC64-pedal fixture -> assert `(m_num, m_den) == (6, 4)`, `rolled_chords == 0`, `triplet_beats == 0`, `pedal_extended >= 1`, and no `<dynamics>` in XML.
- `test_track_a_end_to_end_route_b()`: run `build_track_a_from_notes` (passing `pedal_intervals` inside `transkun_stats["pedal_intervals"]`) in a temp dir with `sep_mode="piano"`, dynamic velocity spread (`p90 - p10 >= 30`), a rolled chord, a triplet beat, true notes, and weak ghost notes -> assert `report["algo_version"] == 2`, `report["violations"] == []`, `report["roundtrip"]["piano"]["ok"] is True`, `report["xml_integrity"]["ok"] is True`, `report["hand_split"]["pedal_extended"] == 0`, `0 < report["denoise"]["dropped_total"] < report["denoise"]["input_notes"] // 2`, and `track_a.py` argparse default for `--min-velocity` is `None`.
- `test_track_a_micro_pedal_fallback_to_bridge()`: run `build_track_a_from_notes` with raw `pedal_intervals=[[0.0, 0.08]]` (`< 0.5` beats, filtered to `pedal_events == []`) -> assert `len(report["pedal_events"]) == 0` and note-level `pedal_extended` fallback executes cleanly without XML `<pedal>` tags.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_route_b`
Expected: FAIL (`ImportError: cannot import name 'TRACK_A_ALGO_VERSION' from 'pianosheet.track_a'`).

- [ ] **Step 3: Wire Route B into `pianosheet/track_a.py`**

Implement the exact `process_song` and `build_track_a_from_notes` contracts above, recording `algo_version`, `denoise`, `pedal_events`, `dynamics_events`, and `xml_integrity` in `report.json` and `_render_proofread`.

- [ ] **Step 4: Run ALL 8 self-test suites**

Run:
```powershell
.\.venv\Scripts\python.exe -m pianosheet.selftest_route_b; `
.\.venv\Scripts\python.exe -m pianosheet.selftest_a; `
.\.venv\Scripts\python.exe -m pianosheet.selftest; `
.\.venv\Scripts\python.exe -m pianosheet.selftest_simplify; `
.\.venv\Scripts\python.exe -m pianosheet.selftest_solo; `
.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics; `
.\.venv\Scripts\python.exe -m pianosheet.selftest_pack; `
.\.venv\Scripts\python.exe -m pianosheet.selftest_ui
```
Expected: 8/8 PASS, exit code 0.

- [ ] **Step 5: Run 4-song Track A benchmark + Route A real-song regression check + PDF visual spot-check**

- Run Track A on the 4 benchmarks into `results\v2-track-a-route-b` (reusing cached stems/raw MIDI from `results\v2-track-a` if present) and verify objective thresholds:
  - All 4 songs: `violations == []`, `roundtrip["piano"]["ok"] is True`, `xml_integrity["ok"] is True`.
  - Pure piano (`kevin_macleod-heartbreaking`, `beethoven-sonata-28-op101-mvt1`): `dropped_total / input_notes <= 0.05`, `trimmed_cross + dropped_guard <= baseline`.
  - Pop separated (`adele-someone-like-you`, `rihanna-stay`): `0.01 <= dropped_total / input_notes <= 0.45`.
- Run Route A regression check (`adele-someone-like-you` `solo_standard` against baseline `results` note count/metrics, zero fallback).
- Visually inspect representative PDF pages via `read_file`.

- [ ] **Step 6: Commit**

```bash
git add pianosheet/track_a.py pianosheet/selftest_route_b.py
git commit -m "feat(route-b): integrate Track A denoiser, triplets, rolled chords, beam split, pedal, and dynamics"
```
