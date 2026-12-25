# PianoSheet v2 Architecture — Dual-Track (Track A + Track B) with Shared Engraving & WAV Audit

> Date: 2026-12-25 | Status: Phase 0 & Phase 1 Design (Approved)
> Supersedes the single-pipeline assumption of Stages 0–3 while keeping all Stage 0–3 files frozen as historical/fallback baselines.

## 1. Why the Architecture Changed

Visual inspection of Stage 2/3 PDFs revealed that engineering self-consistency (`violations=0`, `roundtrip=PASS`, deterministic hashes) did **not** guarantee playable or readable piano sheet music:

- **Stage 3 Lead Sheet (Basic Pitch + Demucs)**: Piano bleed in pure-piano intros caused phantom low-register notes; vocal phrasing fragmented into jagged 16th-note rests and 2.5-octave leaps; Beat This! locked onto double-time (`136.364 BPM` on Adele's 67 BPM ballad).
- **Stage 2 Accompaniment (BTC + Beat This! + static stab/arp)**: Every bar repeated identical 4-beat block chords with no section contrast or slash basslines; key estimation missed Adele's A major (`D major` instead); explicit `accidental=0` produced a wall of `♮` signs across Rihanna; titles rendered as `"Music21 Fragment"`.

Meanwhile, inspecting the local **SheetSage2** outputs already generated for A/B comparison showed clean bar-aligned lead sheets (`♩=67`, `K:A`, `% intro`/`% verse`/`% pre-chorus`/`% chorus`, slash chords `C#m/G#`, silent vocal intro, and the exact piano intro arpeggio in `V: Ins`).

## 2. Core Shift in Verification Standard

A generated score is only considered **passing** when ALL of the following hold:
1. Engineering gates pass: `violations == 0`, MusicXML (`stripTies()`) & MIDI round-trip pass, deterministic metadata/JSON/MD output.
2. **Visual PDF inspection** confirms readable notation: proper title/composer, integer BPM, correct key signature, zero spurious `♮` walls, section rehearsal marks, slash chords, clean cross-barline ties.
3. **Audible WAV verification** via MuseScore 4 CLI:
   - Standalone **Piano WAV** (`<song>.piano.wav`) for listening to the sheet as written.
   - Time-synced **L/R Comparison WAV** (`<song>.compare.wav`): Left = Original audio, Right = Generated piano locked to exact real-song bar boundaries so sync drift or wrong chords are immediately audible.

## 3. Dual-Track Architecture

All new code lives in the `pianosheet/` package. Legacy `stage0_*.py`, `stage1_*.py`, `stage2_*.py`, `stage3_*.py`, `tools/`, `Datasets/`, `audio/`, and existing `results/` subdirectories remain untouched.

```
                         ┌─→ [Track A: Faithful Piano Transcription] (Phase 2 — next)
                         │     RoFormer piano stem (mixed songs only) → Transkun V2 (velocity + pedal)
                         │     → beat-aligned quantization + DP two-hand split
Input Audio ─────────────┤
                         │
                         └─→ [Track B: Lead Sheet + Structure-Aware Piano-Vocal] (Phase 1 — current)
                               SheetSage2 backbone (events.json, playback.json, chord.lab, structure.lab, key.lab)
                               → auto vocal octave normalization (median > 71 → -12)
                               → section-aware & slash-bass-aware accompaniment + DP voice leading
                                       │
                                       ▼
                     [Shared Engraving & Audit Layer: engrave.py + audio_render.py]
                       MusicXML (clean key/title/ties/rehearsal marks/slash chords, zero spurious ♮)
                         ├─→ MuseScore 4 → PDF (mandatory visual check)
                         ├─→ MuseScore 4 → <song>.piano.wav (sheet playback)
                         └─→ Synced L/R <song>.compare.wav (per-measure tempo-locked comparison)
```

### Track B Details (Phase 1)
- **Inputs**: Audio file + SheetSage2 output directory (`events.json`, `playback.json`, `chord.lab`, `structure.lab`, `key.lab`, `beat.lab`). Reuses cached SheetSage2 outputs when present; invokes `.venv-sheetsage2` via subprocess with `PYTHONUTF8=1` when missing.
- **Time Alignment**: Piecewise linear interpolation per measure (`MeasureInfo.start_s..end_s` → `active_slot_start..active_slot_end`), eliminating constant-BPM rubato drift.
- **Vocal Octave Policy**: `auto` shifts `vocal_notes` by `-12` if median MIDI `> 71` (converting treble-clef transposed notation back to sounding range). `ins_notes` are never shifted.
- **Accompaniment Textures**:
  - `intro` / `interlude`: Uses actual `ins_notes` on RH when present + sustained LH bass; otherwise gentle 8th-note ascending arpeggio.
  - `verse`: Gentle broken/rolled RH pattern + sustained LH bass (with soft fifth pulse in 4/4 single-chord bars).
  - `pre-chorus` / `bridge`: Continuous 8th-note RH arpeggio + LH bass on strong beats.
  - `chorus`: Fuller rhythmic RH comping + LH octave bass (respecting `span <= 12`).
  - `outro`: Tapering sustained RH chord + sustained LH bass.
- **Playability Constraints** (verified independently by `check_playability`): RH ≤ 5 notes, LH ≤ 2 notes, span ≤ 12 semitones per hand, `min(RH) > max(LH)` on overlapping intervals, MIDI ∈ `[21, 108]`.
- **Outputs** (`results/v2-track-b/<song_id>/`):
  - `<song>.leadsheet.{musicxml,mid,pdf}`
  - `<song>.piano.{musicxml,mid,pdf}` (3-staff Piano-Vocal)
  - `<song>.piano.wav`
  - `<song>.compare.wav`
  - `report.json`, `proofread.md`

### Track A Details (Phase 2 — Planned)
- Dedicated piano stem separation (Mel-Band / BS-RoFormer, avoiding leaky `htdemucs_6s`) for mixed recordings; skipped for solo piano.
- **Transkun V2** (MIT, velocity + sustain pedal) for high-fidelity piano transcription.
- Beat-aligned quantization + DP two-hand split feeding into the exact same `engrave.py` + `audio_render.py` layer.

## 4. Verified music21 10.5.2 & MuseScore 4 Pitfalls

1. **Explicit `accidental=0` prints a wall of `♮` signs**: In `music21.pitch.Pitch`, pass `accidental=alter` **only** when `alter != 0`; when `alter == 0`, call `Pitch(step=step, octave=octave)` and run `part.makeAccidentals(inPlace=True)`.
2. **`Pitch(alter=)` silently drops `alter`**: `**keywords` swallows it without raising an error, dropping sharps/flats by a semitone.
3. **`MetronomeMark` must live inside `Measure`**: Placing it on `Part` or `Score` causes MusicXML export to silently drop `<sound tempo>` / `<metronome>`.
4. **`harmony.Harmony` leaks into MIDI export**: Always deep-copy and remove `Harmony` elements before writing MIDI or playback scores.
5. **Explicit `fp=` on `score.write('musicxml', fp=...)`**: Omitting `fp` writes into the current working directory.
6. **MuseScore 4 MIDI vs MusicXML WAV sync**:
   - `MuseScore4.exe -o out.wav in.mid` strips leading silence (`14.16s` first note starts at `0.00s` in WAV).
   - `MuseScore4.exe -o out.wav in.musicxml` preserves leading rests to **~3 ms** accuracy (`expected 4.000s`, `actual 4.003s`) and obeys per-measure `<sound tempo>` changes to **~1 ms** (`expected 2.000s`, `actual 1.999s`).
   - Therefore, synced comparison WAVs MUST be rendered from a per-measure tempo-locked MusicXML score, aligned with `shift_s = m0.start_s - (m0.leading_rest_slots / 4.0) * (60.0 / m0.local_bpm)`.
7. **`ChordSymbol(figure=)` rejects flat roots**: Always construct with `harmony.ChordSymbol(root=root_name, kind=kind, bass=bass_name)`.
8. **License note**: SheetSage2 weights are **CC BY-NC 4.0** (code via YuE repo is Apache-2.0, snapshot has no separate license). All usage remains strictly personal and non-commercial.
