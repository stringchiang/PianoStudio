# 專案 3：左右手獨立靜音跟練、白鍵同步變調分軌、首調／固定調簡譜切換 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver three integrated practice features across Windows Desktop/Server and Offline iPad PWA: (1) WebAudio MuseScore-sampled LH/RH independent mute/solo playback, (2) `ffmpeg librubberband` white-key (`C/Am`) pitch-shifted 3-stem playback & Schema v1 packaging, and (3) Movable-do / Fixed-do Jianpu toggle on the falling-notes piano roll and keyboard.

**Architecture:** A 30-note MuseScore 4 Grand Piano sample bank (`MIDI 21..108`, every 3 semitones) is packed once into `piano_bank.bin` + `manifest.json` inside `ui_static/samples/piano/` and driven by a UMD WebAudio lookahead scheduler (`piano_sampler.js`) whenever single-hand mode is active. On the PC backend, `piano_sep.py` generates formant-preserving white-key shifted 3-stem MP3s under `stems/shift_<p|m><1..6>/`, exposed via `/api/stems/shift` & `/files/stems/<id>/<tag>/<fn>` and bundled backward-compatibly into `.pianosheet.zip` Schema v1 across all export entry points (`LanShareManager` + `PackExportManager`). `piano_roll.js` parses `handSplitMeta`, deduplicated `tempoEvents`, `keyChanges`, `step`, and `alter` to power both strict two-staff hand splitting and Movable-do (La-based minor) labels on bars and diatonic keys.

**Tech Stack:** Python 3.11 (Werkzeug WSGI, `music21`, `soundfile`, `numpy`, `scipy`, `ffmpeg` with `librubberband`, MuseScore 4 CLI), Vanilla JS (UMD browser + Node testable, WebAudio API, Canvas 2D, IndexedDB), Playwright (`.venv-guide\Scripts\python.exe`).

**Spec:** [Docs/superpowers/specs/2026-12-27-practice-audio-solfege-design.md](../specs/2026-12-27-practice-audio-solfege-design.md) (Draft v4)

## Global Constraints

- **Zero `/static/` literals in JS/CSS**: Never write `"/static/"` in any `.js` or `.css` file under `pianosheet/ui_static/` (enforced by `selftest_ui.py` and `build_pwa.py`). Resolve `samples/piano/*` relative to `document.currentScript.src`.
- **PWA media safety rail**: Keep `FORBIDDEN_SUFFIXES = {".mp3", ".wav", ".ckpt", ".pt", ".zip"}` intact in `tools/pwa_builder/build_pwa.py`; bundle the piano sample bank as `samples/piano/piano_bank.bin` + `samples/piano/manifest.json` (`<= 2.0 MB` target, `<= 2.5 MB` verify cap).
- **Schema v1 backward compatibility**: Keep `SCHEMA_VERSION = 1` in `song_pack.py` and `storage_adapter.js`; `stems.shifted` is optional so older `.pianosheet.zip` packs import and play cleanly.
- **Constant-tempo piano clock**: `piano` mode (`piano.wav`, `timeToWholeNotes(t, "piano")`, `PianoSampler`) shares the single constant `syncMap.bpm` (`sec = wn * (240 / bpm)`).
- **Strict hand-split eligibility**: `canSplitHands = Boolean(staves >= 2 && hasExplicitStaff1 && hasExplicitStaff2 && rhCount > 0 && lhCount > 0)`; default fallback to `"RH"` never sets `hasExplicitStaff1 = true`.
- **Shell & venvs**: Windows PowerShell 5.1 (`;` and `$LASTEXITCODE`, never `&&`). Use `.\.venv\Scripts\python.exe` for Python tests and `.\.venv-guide\Scripts\python.exe` for Playwright (`verify_pwa.py`).

## Review Focus

1. **Stale shifted stems after re-extracting original stems**: Re-running `build_practice_stems_from_wavs` must delete existing `stems/shift_*` subdirectories, and `build_shifted_stems` must invalidate cache if source `(size, mtime_ns)` changes. *(Pinned in Task 4)*
2. **Orphaned voices / dual-audio overlap on live hand switch, seek, or stop**: Switching `both ↔ lh ↔ rh`, seeking, or switching to `stems` mid-playback must immediately stop/fade previous voices (`<= 20ms`), increment generation `seq`, and never leave two audio engines playing simultaneously. *(Pinned in Tasks 2, 6, 7)*
3. **Legacy packs without `stems.shifted` and naturally C/Am songs (`transpose_semitones === 0`)**: Must never issue `POST /api/stems/shift` with `semitones=0`, and must gracefully unlock/use original stems for `0` shift or show fallback notice on old offline packs. *(Pinned in Tasks 5, 6)*
4. **Ambiguous MusicXML staff/tempo edge cases**: Scores with `<staff>2</staff>` but zero explicit `<staff>1</staff>` must yield `canSplitHands === false`; single mid-score tempo events without an opening tempo must set `hasMidScoreTempoChange === true`, while duplicate opening `<metronome>` + `<sound tempo>` must NOT false-trigger. *(Pinned in Task 3)*
5. **Subpath PWA offline sample fetch (`/pianostudio/`)**: `piano_sampler.js` must fetch `./samples/piano/manifest.json` and `./samples/piano/piano_bank.bin` relative to script URL with zero `/api/` or `/static/` requests while offline. *(Pinned in Tasks 1, 2, 6, 7)*

---

### Task 1: 30-Key MuseScore Piano Sample Bank Generator & PWA Builder Guard

**Files:**
- Create: `tools/gen_piano_samples.py`
- Create (generated asset): `pianosheet/ui_static/samples/piano/piano_bank.bin`
- Create (generated asset): `pianosheet/ui_static/samples/piano/manifest.json`
- Modify: `tools/pwa_builder/build_pwa.py:255-395`

**Interfaces:**
- Consumes: `pianosheet.common.get_musescore_exe`, `pianosheet.common.get_ffmpeg_exe`, `pianosheet.common.subprocess_text_kwargs`
- Produces:
  - `ANCHOR_MIDIS = tuple(range(21, 109, 3))` (30 anchors: `21, 24, ..., 108`)
  - `pianosheet/ui_static/samples/piano/manifest.json` schema:
    `{"version": 1, "format": "audio/mpeg", "sample_rate": 44100, "bank": "piano_bank.bin", "notes": [{"midi": int, "offset": int, "length": int}, ...]}`
  - `verify_piano_sample_bank(samples_dir: Path, max_bytes: int = 2_500_000) -> list[str]` in `tools/gen_piano_samples.py`
  - `tools/pwa_builder/build_pwa.py:verify_dist` validates `samples/piano/manifest.json` + `samples/piano/piano_bank.bin` (`<= 2.5 * 1024 * 1024`, 30 anchors, valid slice bounds) while keeping `FORBIDDEN_SUFFIXES` unchanged.

- [ ] **Step 1: Add sample bank verification check to `tools/pwa_builder/build_pwa.py`**

In `verify_dist(out_dir: Path)` (right after check #1 `FORBIDDEN_SUFFIXES`), add check #1b validating `samples/piano/manifest.json` and `samples/piano/piano_bank.bin`:
- Both files exist in `out_dir`.
- `piano_bank.bin` size is `> 0` and `<= int(2.5 * 1024 * 1024)`.
- `manifest.json` parses cleanly with `version == 1`, `format == "audio/mpeg"`, `bank == "piano_bank.bin"`, `len(notes) == 30`, MIDI list equals `list(range(21, 109, 3))`, and every entry has `0 <= offset`, `length > 0`, `offset + length <= bin_size`.

- [ ] **Step 2: Run `build_pwa.py --self-test` to confirm RED failure before bank exists**

Run: `.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --self-test`
Expected: FAIL mentioning missing `samples/piano/manifest.json` / `samples/piano/piano_bank.bin`.

- [ ] **Step 3: Implement `tools/gen_piano_samples.py`**

Create `tools/gen_piano_samples.py` with:
- `ANCHOR_MIDIS = tuple(range(21, 109, 3))` (30 notes covering `A0=21` to `C8=108`).
- `trim_and_normalize_note(mono: np.ndarray, sr: int, max_s: float = 2.6, fade_out_s: float = 0.15) -> np.ndarray`: trims leading samples below `-50 dBFS` keeping `2 ms` pre-attack margin, caps length to `max_s`, applies linear fade-out over the last `fade_out_s`, peak-normalizes to `-3 dBFS` (`10 ** (-3 / 20)`).
- `generate_bank(out_dir: Path, bitrate: str = "64k") -> dict`: builds a temporary `music21` single-part piano MusicXML containing all 30 notes spaced generously (`4.0 s` each at 60 BPM = 1 whole note + 3 rests, velocity 80 / `mf`), renders one WAV via MuseScore 4 CLI (`get_musescore_exe()`), slices each note window, runs `trim_and_normalize_note`, encodes each slice to mono 44.1 kHz MP3 (`-ac 1 -ar 44100 -b:a <bitrate>`) via `ffmpeg`, concatenates bytes into `piano_bank.bin`, and writes `manifest.json` atomically.
- `verify_piano_sample_bank(samples_dir: Path, max_bytes: int = 2_000_000) -> list[str]` + CLI flags `--out-dir`, `--bitrate`, `--verify`.

- [ ] **Step 4: Generate the real MuseScore 4 sample bank and verify**

Run:
```powershell
.\.venv\Scripts\python.exe tools\gen_piano_samples.py; if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv\Scripts\python.exe tools\gen_piano_samples.py --verify; if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --self-test; if ($LASTEXITCODE -ne 0) { exit 1 }
```
Expected: `piano_bank.bin` generated (`<= 2.0 MB`, typically ~0.6–0.9 MB), `--verify` passes with 30 valid MP3 slices, `build_pwa.py --self-test` prints `SELF-TEST PASS`.

- [ ] **Step 5: Commit**

```powershell
git add tools/gen_piano_samples.py tools/pwa_builder/build_pwa.py pianosheet/ui_static/samples/piano/manifest.json pianosheet/ui_static/samples/piano/piano_bank.bin
git commit -m "feat(sampler): generate 30-key MuseScore piano sample bank and verify in PWA build"
```

---

### Task 2: WebAudio Piano Sampler Engine (`piano_sampler.js`) + Node Unit Tests

**Files:**
- Create: `pianosheet/ui_static/piano_sampler.js`
- Create: `tools/pwa_builder/test_piano_sampler.js`

**Interfaces:**
- Consumes: `samples/piano/manifest.json` & `samples/piano/piano_bank.bin` (from Task 1), parsed note objects `{ midi, wnStart, wnEnd, hand }` (from `piano_roll.js`)
- Produces (`window.PianoSampler` & `module.exports`):
  - `selectNearestSample(targetMidi, anchorMidis) -> { anchorMidi: number, playbackRate: number }`
  - `filterNotesByHandMode(notes, handMode) -> Array<Note>` (`"both" | "lh" | "rh"`)
  - `wnToPianoSec(wn, bpm) -> number` (`wn * (240 / bpm)`)
  - `collectNotesInWindow(notes, bpm, fromSec, toSec, startIdx) -> { due: Array<{ note, startSec, endSec }>, nextIdx: number }`
  - `resolveBankUrls(scriptBaseUrl) -> { manifestUrl: string, bankUrl: string }` (zero `/static/` literal)
  - `createSamplerPlayer(options?) -> { ensureLoaded(audioCtx), isLoaded(), isPlaying(), getCurrentTime(), getDuration(), getRate(), getActiveVoiceCount(), setRate(newRate), start(notes, opts), stop(resetOffset?), dispose() }`
    - `start(notes, { audioCtx, bpm, offsetSec, rate, handMode, startAtCtxTime, durationSec, onEnded })`
    - `setRate(newRate)`: if playing, captures `cur = getCurrentTime()`, stops old lookahead timer and fades/stops previously scheduled voices (so old-rate notes never fire), re-anchors `offsetSec = cur`, `rate = newRate`, `t0 = audioCtx.currentTime + 0.025`, resets note cursor to `cur`, and resumes lookahead scheduling immediately with unchanged per-note sample pitch `playbackRate`.

- [ ] **Step 1: Write failing Node tests in `tools/pwa_builder/test_piano_sampler.js`**

Test all pure helpers and mock-AudioContext runtime behaviors:
```js
// 1. selectNearestSample across ALL 88 keys (MIDI 21..108) with 30 anchors:
//    - Every key 21..108 has |targetMidi - anchorMidi| <= 1
//    - Exact anchor gives playbackRate === 1.0
//    - Tie-break prefers higher anchor consistently (e.g. anchors [60, 62], target 61 -> 62)
// 2. filterNotesByHandMode: "both" returns all, "lh" only LH, "rh" only RH
// 3. wnToPianoSec: wnToPianoSec(1, 120) === 2.0; inverse of t * (bpm / 240)
// 4. collectNotesInWindow: skips notes < fromSec, returns [fromSec, toSec), advances nextIdx monotonically, handles ties & empty arrays
// 5. resolveBankUrls: works for both "http://127.0.0.1:8765/static/piano_sampler.js" and "https://example.com/pianostudio/piano_sampler.js" with zero "/static/" literal in source code
// 6. Mock AudioContext lifecycle:
//    - ensureLoaded fetches manifest + bank once (concurrent calls share single Promise) and decodes 30 slices
//    - start() schedules notes at t0 + (noteStartSec - offsetSec) / rate with correct sample playbackRate (speed 0.75x does NOT alter pitch)
//    - setRate(0.75) mid-playback: advance mock ctx by 0.50s at 1.0x (cur≈0.50s), call setRate(0.75), advance ctx by 0.80s -> assert cur≈0.50 + 0.80*0.75 = 1.10s (±0.03s), old scheduled voices stopped, newly scheduled note timestamps scale by 1/0.75, and BufferSource.playbackRate.value remains 2**((midi-anchor)/12) (pitch unchanged)
//    - MAX_VOICES (48) steals oldest voice cleanly
//    - stop() clears timer, ramps & stops every active voice (getActiveVoiceCount() === 0), bumps seq so late async decode never starts playback
//    - getCurrentTime() clamps to >= offsetSec before startAtCtxTime is reached (no backward jump during Count-in)
```

- [ ] **Step 2: Run Node test to verify RED failure**

Run: `node tools/pwa_builder/test_piano_sampler.js`
Expected: FAIL with `Cannot find module '../../pianosheet/ui_static/piano_sampler.js'`.

- [ ] **Step 3: Implement `pianosheet/ui_static/piano_sampler.js`**

Write UMD module implementing all exported pure helpers and `createSamplerPlayer`:
- Capture script base URL at load time (`typeof document !== "undefined" && document.currentScript ? document.currentScript.src : ""`), falling back to `window.location.href`; resolve `./samples/piano/manifest.json` and `./samples/piano/<manifest.bank>` via `new URL(...)`. Zero `/static/` string anywhere in the file.
- Output graph: `source -> noteGain -> masterGain (0.85) -> DynamicsCompressorNode (threshold=-12, knee=12, ratio=4, attack=0.003, release=0.15) -> audioCtx.destination`.
- Lookahead interval `25 ms`, lookahead window `0.12 * rate` score seconds, per-note release `0.09 s` after `Math.max(0.05, (endSec - startSec) / rate)`, voice cap `MAX_VOICES = 48`, `stop()` ramps active gains to `0` over `0.015 s` and calls `source.stop(now + 0.02)`.
- End detection: if `getCurrentTime() >= durationSec - 0.02` and `onEnded` callback provided, stop cleanly and invoke `onEnded()`.

- [ ] **Step 4: Run Node test to verify GREEN**

Run: `node tools/pwa_builder/test_piano_sampler.js`
Expected: `ALL ASSERTIONS PASSED` (exit code 0).

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/ui_static/piano_sampler.js tools/pwa_builder/test_piano_sampler.js
git commit -m "feat(sampler): add UMD WebAudio piano_sampler.js engine and Node unit tests"
```

---

### Task 3: `piano_roll.js` Hand-Split Metadata, Tempo Detection, Movable-do Jianpu & Muted-Hand Visuals

**Files:**
- Modify: `pianosheet/ui_static/piano_roll.js`
- Create: `tools/pwa_builder/test_piano_roll.js`

**Interfaces:**
- Consumes: MusicXML string from `app.js`
- Produces (`window.PianoRollEngine` & `module.exports`):
  - `parseMusicXml(xmlText, domParserOverride?)` extended return object:
    `{ notes, measureStartsWn, minMidi, maxMidi, totalWn, keyChanges, tempoEvents, hasMidScoreTempoChange, handSplitMeta }`
    - Each note now also includes `step: string` (`"C".."B"`) and `alter: number` (`-2..2`, default `0`).
    - `handSplitMeta`: `{ staves, hasExplicitStaff1, hasExplicitStaff2, rhCount, lhCount, canSplitHands }` where `canSplitHands = Boolean(staves >= 2 && hasExplicitStaff1 && hasExplicitStaff2 && rhCount > 0 && lhCount > 0)`.
    - `keyChanges`: `Array<{ wnStart: number, fifths: number, mode: "major"|"minor", doPc: number }>` (default `[{ wnStart: 0, fifths: 0, mode: "major", doPc: 0 }]`).
    - `tempoEvents`: deduplicated `Array<{ wnStart: number, bpm: number }>`; `hasMidScoreTempoChange: boolean`.
  - `keyAlterForStep(step, fifths) -> -1 | 0 | 1`
  - `parseKeyStringToInfo(keyStr) -> { fifths: number, mode: "major"|"minor", doPc: number } | null`
  - `formatSolfegeLabel(midi, { system, doPc, alter, fifths, step }) -> string`
  - `formatMovableKeyBadge(keyInfo) -> string` (e.g. `"1=G"`, `"1=G (Em)"`, `"1=C (Am)"`, `"1=Bb"`)
  - `PianoRollView` new methods/options:
    - `setOptions({ solfegeSystem?, mutedHands?, keyHint?, ... })`
    - `getNotes() -> Array<Note>`
    - `getHandSplitMeta() -> HandSplitMeta`
    - `hasMidScoreTempoChange() -> boolean`
    - `getCurrentKeyInfo(wn?) -> KeyInfo`

- [ ] **Step 1: Write failing Node tests in `tools/pwa_builder/test_piano_roll.js`**

Write a lightweight minimal DOMParser helper (matching existing Node XML tests or regex/tree XML parser sufficient for MusicXML fixtures) and test:
```js
// 1. handSplitMeta boundaries:
//    - Standard 2-staff piano (<staves>2</staves>, <staff>1</staff> + <staff>2</staff>) -> canSplitHands === true
//    - Single-staff leadsheet (no <staves>2</staves>) -> canSplitHands === false
//    - 2-staff with <staff>2</staff> ONLY and unmarked notes defaulting to RH -> hasExplicitStaff1 === false, canSplitHands === false
//    - 2-staff with explicit staff 1 & 2 PLUS one unmarked note in LH voice -> inherits LH via voice map, canSplitHands === true
//    - 2-staff with only RH notes (lhCount === 0) -> canSplitHands === false
// 2. tempoEvents deduplication & hasMidScoreTempoChange:
//    - Opening measure with BOTH <metronome><beat-unit>quarter</beat-unit><per-minute>100</per-minute></metronome> AND <sound tempo="100"/> -> deduplicated to 1 event at wn 0, hasMidScoreTempoChange === false
//    - Dotted-quarter = 80 metronome -> converted to 120 quarter-BPM
//    - Single tempo event at measure 4 (wn > firstNoteWn + 1e-3, no opening tempo) -> hasMidScoreTempoChange === true
//    - Two tempo events (100 -> 120) -> hasMidScoreTempoChange === true
// 3. Movable-do & La-based minor:
//    - C major (fifths=0): C->1, F#->#4
//    - G major (fifths=1): G->1, F#->7, F♮ (step="F", alter=0) -> "b7" (NOT "#6"!)
//    - F major (fifths=-1): F->1, Bb->4, B♮ (step="B", alter=0) -> "#4" (NOT "b5"!)
//    - A minor (fifths=0, mode="minor"): doPc=0, A->6, C->1; badge "1=C (Am)"
//    - E minor (fifths=1, mode="minor"): doPc=7, E->6, G->1, F#->7; badge "1=G (Em)"
//    - C minor (fifths=-3, mode="minor"): doPc=3, C->6, Eb->1; badge "1=Eb (Cm)"
//    - Mid-song modulation (measure 1 C major -> measure 2 D major): keyChanges has 2 entries
//    - Fixed-do mode preserves exact legacy SOLFEGE_BAR_LABELS ("1", "#1", ..., "7")
//    - parseKeyStringToInfo handles "F# minor", "Bb major", "C major", "A minor", invalid -> null
```

- [ ] **Step 2: Run Node test to verify RED failure**

Run: `node tools/pwa_builder/test_piano_roll.js`
Expected: FAIL because `keyAlterForStep`, `formatSolfegeLabel`, `handSplitMeta`, `tempoEvents` do not exist yet.

- [ ] **Step 3: Implement MusicXML parser extensions, Movable-do helpers, and `PianoRollView` rendering in `pianosheet/ui_static/piano_roll.js`**

- Extend `parseMusicXml`:
  - Track `maxStaves`, `voiceLastStaff` (Map), `hasExplicitStaff1`, `hasExplicitStaff2`, `rhCount`, `lhCount`, `firstNoteWn`.
  - Parse `<attributes><staves>`, `<attributes><key>` (`<fifths>`, `<mode>`), `<direction><sound tempo="...">` and `<direction-type><metronome>` (`<beat-unit>`, `<beat-unit-dot>`, `<per-minute>` -> quarter-note BPM), plus direct `<sound tempo="...">` inside `<measure>`.
  - Deduplicate `tempoEvents` by `(Math.round(wn * 1000), Math.round(bpm * 10))` and compute `hasMidScoreTempoChange`.
  - Preserve `step` and `alter` on every note object; when `staves >= 2` and `<staff>` is omitted on a note, inherit `voiceLastStaff.get(voice)` else default `"RH"` without touching `hasExplicitStaff1`.
- Implement pure functions `keyAlterForStep`, `parseKeyStringToInfo`, `formatSolfegeLabel`, `formatMovableKeyBadge`, `getKeyInfoAtWn`.
- Update `PianoRollView`:
  - Store `solfegeSystem` (`"fixed" | "movable"`, default `"fixed"`), `mutedHands` (`{ LH: false, RH: false }`), `keyChanges`, `handSplitMeta`, `tempoEvents`, `hasMidScoreTempoChangeFlag`, `keyHintInfo`.
  - Falling bars: if `barLabelMode === "solfege"`, compute label via `formatSolfegeLabel` using key at `nt.wnStart`. If `this.mutedHands[nt.hand]`, render fill at `globalAlpha = 0.38` with dashed stroke (`ctx.setLineDash([4, 3])`) and reset dash/alpha before drawing crisp high-contrast bar text (`alpha = 0.92`).
  - Keyboard: in `keyLabelMode === "solfege"` + `solfegeSystem === "movable"`, draw `1–7` on ALL diatonic keys (`relPc ∈ {0,2,4,5,7,9,11}`), including white bold labels on diatonic black keys when `this.blackW >= 9`, leaving non-diatonic keys clean while keeping `C4` badge on MIDI 60. Soften hit glow/key fill opacity (`0.42`) for muted hand.
  - Export all new pure helpers on `PianoRollEngine`.

- [ ] **Step 4: Run Node test to verify GREEN**

Run: `node tools/pwa_builder/test_piano_roll.js`
Expected: `ALL ASSERTIONS PASSED` (exit code 0).

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/ui_static/piano_roll.js tools/pwa_builder/test_piano_roll.js
git commit -m "feat(piano-roll): add movable-do solfege, handSplitMeta, tempo detection, and muted-hand visuals"
```

---

### Task 4: White-Key Pitch-Shifted Stems Engine (`piano_sep.py`) + Sync & Pitch Verification

**Files:**
- Modify: `pianosheet/piano_sep.py`
- Create: `pianosheet/selftest_stems_shift.py`

**Interfaces:**
- Consumes: `pianosheet.common.get_ffmpeg_exe`, `pianosheet.common.PianoSheetError`, `pianosheet.score_assets.get_song_op_lock`
- Produces in `pianosheet/piano_sep.py`:
  - `SHIFT_TAG_RE = re.compile(r"^shift_[pm][1-6]$")`
  - `shift_tag(semitones: int) -> str` (validates `isinstance(semitones, int) and not isinstance(semitones, bool) and -6 <= semitones <= 6 and semitones != 0`; returns `"shift_pN"` / `"shift_mN"`)
  - `parse_shift_tag(tag: str) -> int | None`
  - `build_shifted_stems(song_id: str, semitones: int, results_root: Path, *, audio_bitrate: str = "160k", force: bool = False) -> dict`
    - Returns `{"song_id", "semitones", "shift_tag", "duration_s", "max_raw_len_diff_ms", "has_band", "cached", "stems_dir", "files": {"vocals": ..., "piano": ..., "band"?: ...}}`
  - `_encode_wav_array_to_mp3(data, sr: int, out_mp3: Path, bitrate: str = "192k") -> Path` (backward-compatible default `"192k"`)
  - `build_practice_stems_from_wavs` prunes any stale `stems/shift_*` directories before/after writing new original stems.

- [ ] **Step 1: Write failing self-test in `pianosheet/selftest_stems_shift.py`**

Include tests covering:
1. `shift_tag` & `parse_shift_tag`: valid `-6..-1, 1..6` round-trip; rejects `0`, `7`, `-7`, `True`, `"3"`, `"../shift_m1"`.
2. **Real `ffmpeg librubberband` synthetic 3-stem test (`semitones=-3`)**:
   - Synthesize 3 stereo 44.1 kHz MP3 stems (`vocals.mp3`, `piano.mp3`, `band.mp3`, `3.5 s` long) containing clean 440 Hz / 523.25 Hz / 329.63 Hz sine bursts with crisp onset envelopes at `t = 0.50 s, 1.50 s, 2.50 s`, plus `stems.json`.
   - Call `build_shifted_stems("synth_song", -3, results_root)`.
   - Assert **equal length**: decoded sample lengths of `vocals.mp3`, `piano.mp3`, `band.mp3` differ by `<= 25 ms`, and duration matches original within `<= 50 ms`; `meta.json` contains `max_raw_len_diff_ms <= 50.0`.
   - Assert **cross-stem onset sync**: compute RMS energy envelopes (5 ms hop) of shifted `vocals` vs `piano` and `vocals` vs `band`, find peak cross-correlation lag, and assert `abs(lag_ms) <= 15.0`.
   - Assert **pitch shift accuracy**: FFT dominant peak of shifted `piano` burst around `t = 0.55..0.85 s` matches `523.25 * 2**(-3/12)` within `±1.5%`.
3. **Cache hit & staleness invalidation**:
   - Second call returns `cached=True` without re-running ffmpeg.
   - Touching/modifying source `vocals.mp3` causes next call to return `cached=False` and regenerate.
4. **Stale `shift_*` pruning**: calling `build_practice_stems_from_wavs` removes existing `stems/shift_m3/` directory.

- [ ] **Step 2: Run test to verify RED failure**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_stems_shift`
Expected: FAIL with `ImportError` (`shift_tag` / `build_shifted_stems` not defined).

- [ ] **Step 3: Implement shifted stem functions in `pianosheet/piano_sep.py`**

- Add `bitrate: str = "192k"` optional param to `_encode_wav_array_to_mp3`.
- In `build_practice_stems_from_wavs`, before writing new stems, remove any existing `stems_dir / "shift_*"` directories (`shutil.rmtree(..., ignore_errors=True)`).
- Implement `shift_tag`, `parse_shift_tag`, `_check_ffmpeg_rubberband()`, and `build_shifted_stems(...)`:
  - Check source `stems.json`, `vocals.mp3`, `piano.mp3` (and optional `band.mp3`); build `sources` dict `{fn: [size, mtime_ns]}`.
  - Cache check against `meta.json` (`semitones`, `audio_bitrate`, `sources`, and file existence).
  - Run `ffmpeg` per stem into temp dir WAV:
    - `vocals`: `rubberband=tempo=1:pitch={ratio:.8f}:formant=preserved:pitchq=quality:transients=smooth:channels=together`
    - `piano` & `band`: `rubberband=tempo=1:pitch={ratio:.8f}:formant=shifted:pitchq=quality:transients=crisp:channels=together`
  - Read shifted WAVs with `soundfile`, compute `max_raw_len_diff_ms`, trim all stems to `min_len`, scale down proportionally if `max(|sum|) > 0.98`, encode to temp MP3s at `audio_bitrate`, atomically move into `stems/<shift_tag>/`, and atomically write `meta.json` last.
  - Hold `get_song_op_lock(song_id)` around generation.

- [ ] **Step 4: Run test to verify GREEN**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_stems_shift`
Expected: All assertions PASS (exit code 0), printing measured `max_raw_len_diff_ms`, cross-stem lag (ms), and pitch ratio accuracy.

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/piano_sep.py pianosheet/selftest_stems_shift.py
git commit -m "feat(stems): add ffmpeg librubberband white-key stem shifter with sync and pitch tests"
```

---

### Task 5: Server Routes, Packager Alignment (`song_pack.py`, `lan_share.py`, `ui.py`) & `storage_adapter.js`

**Files:**
- Modify: `pianosheet/song_pack.py`
- Modify: `pianosheet/lan_share.py`
- Modify: `pianosheet/ui.py`
- Modify: `pianosheet/ui_static/storage_adapter.js`
- Modify: `pianosheet/selftest_pack.py`
- Modify: `pianosheet/selftest_ui.py`
- Modify: `tools/pwa_builder/test_storage_adapter.js`

**Interfaces:**
- Consumes: `build_shifted_stems`, `shift_tag`, `parse_shift_tag`, `SHIFT_TAG_RE` (from Task 4); `samples/piano/*` (from Task 1); `piano_sampler.js` (from Task 2)
- Produces:
  - `song_pack.py`: `ensure_white_key_shifted_stems(song_id, results_root, *, include_white_key=False, shift_stems_fn=None, audio_bitrate="160k", log_cb=None) -> list[int]`
  - `song_pack.py`: `prewarm_and_pack_song(..., shift_stems_fn=None)` calls `ensure_white_key_shifted_stems(..., include_white_key=opts["white_key"])`
  - `lan_share.py`: `LanShareManager(..., shift_stems_fn=None)` forwards `shift_stems_fn` into `prewarm_and_pack_song`
  - `ui.py`:
    - `STATIC_ALLOWED_FILES` += `"piano_sampler.js"`, `"samples/piano/manifest.json"`, `"samples/piano/piano_bank.bin"`
    - `_STATIC_IMMUTABLE_FILES` += `"samples/piano/manifest.json"`, `"samples/piano/piano_bank.bin"`
    - `MIME_OVERRIDES[".bin"] = "application/octet-stream"`
    - `_scan_song_stems` attaches `"shifted": {"-3": {"semitones": -3, "duration_s": ..., "has_band": ..., "urls": {...}}}`
    - `GET /files/stems/<song_id>/<shift_tag>/<filename>` (strict `SHIFT_TAG_RE` + `{"vocals.mp3", "piano.mp3", "band.mp3"}` allowlist + Range)
    - `POST /api/stems/shift` (`{"song_id", "semitones", "force"?}` -> 200 JSON with `urls`, or 400/500)
    - `PackExportManager` runs `ensure_white_key_shifted_stems(song_id, self.results_root, include_white_key=False)` before `export_song_pack`
  - `storage_adapter.js`: `_collectDeclaredPaths` and `buildOfflineSongObject` handle optional `song.stems.shifted` under `schema_version === 1`.

- [ ] **Step 1: Add failing tests in `selftest_pack.py`, `selftest_ui.py`, and `test_storage_adapter.js`**

1. In `pianosheet/selftest_pack.py`:
   - `test_export_song_pack_includes_shifted_stems_and_invalidates_fingerprint`: creates `stems/shift_m3/{meta.json, vocals.mp3, piano.mp3, band.mp3}`, verifies `manifest.song.stems.shifted["-3"]` and `stems/shift_m3/*.mp3` (`ZIP_STORED`) are packed, and fingerprint changes when shifted stems are added.
   - `test_ensure_white_key_shifted_stems_prewarm_and_graceful_degrade`: verifies `prewarm_and_pack_song(..., white_key=True, shift_stems_fn=fake_shift)` invokes `fake_shift` with computed white-key shift; verifies when `fake_shift` raises `PianoSheetError`, packing logs a warning and still succeeds without aborting; verifies `transpose_semitones == 0` (C major) does NOT call `fake_shift`.
2. In `pianosheet/selftest_ui.py`:
   - Add `_test_22_shifted_stems_api_and_static_bank`:
     - `GET /static/piano_sampler.js`, `/static/samples/piano/manifest.json`, `/static/samples/piano/piano_bank.bin` -> 200 OK with expected MIME types (`application/octet-stream` for `.bin`).
     - `POST /api/stems/shift` rejects `semitones=0`, `semitones=7`, invalid `song_id`, missing stems -> 400.
     - With mocked `shift_stems_fn` (injectable on `create_app`), `POST /api/stems/shift` returns 200 with `urls`, `/api/songs` includes `stems.shifted["-3"]`, `GET /files/stems/demo-song/shift_m3/vocals.mp3` returns 200, and traversal/bad tag (`/files/stems/demo-song/..%2Fbad/vocals.mp3`, `/files/stems/demo-song/shift_p9/vocals.mp3`, `/files/stems/demo-song/shift_m3/meta.json`) returns 400/403/404.
     - `POST /api/export-pack/<song_id>` on a song with a cached `c_am` variant triggers `ensure_white_key_shifted_stems` before packing.
3. In `tools/pwa_builder/test_storage_adapter.js`:
   - Test `validateManifest` + `buildOfflineSongObject` with `stems.shifted["-3"]`: declared paths validated, invalid traversal path inside `stems.shifted` rejected, `song.stems.shifted["-3"].urls.vocals` mapped to blob URL; legacy manifest without `stems.shifted` still passes unchanged.

- [ ] **Step 2: Run the 3 test suites to verify RED failure**

Run:
```powershell
.\.venv\Scripts\python.exe -m pianosheet.selftest_pack
.\.venv\Scripts\python.exe -m pianosheet.selftest_ui
node tools/pwa_builder/test_storage_adapter.js
```
Expected: New tests FAIL.

- [ ] **Step 3: Implement changes in `song_pack.py`, `lan_share.py`, `ui.py`, and `storage_adapter.js`**

- `song_pack.py`:
  - Update `_collect_input_files` and `export_song_pack` to include valid `stems/shift_[pm][1-6]/` files (`ZIP_STORED`) and populate `manifest.song.stems["shifted"]`.
  - Add `ensure_white_key_shifted_stems(...)` with graceful `except PianoSheetError as exc:` warning log (non-fatal).
  - Call `ensure_white_key_shifted_stems` inside `prewarm_and_pack_song(..., shift_stems_fn=None)`.
- `lan_share.py`:
  - Accept optional `shift_stems_fn` on `LanShareManager.__init__` and forward to `prewarm_and_pack_song`.
- `ui.py`:
  - Update `STATIC_ALLOWED_FILES`, `_STATIC_IMMUTABLE_FILES`, `MIME_OVERRIDES`.
  - Extend `_scan_song_stems` with `"shifted"` map.
  - Extend `/files/stems/` handler to support both 2-segment original stems and 3-segment `<song_id>/<shift_tag>/<filename>` (strict `SHIFT_TAG_RE` + `{"vocals.mp3", "piano.mp3", "band.mp3"}`).
  - Add `POST /api/stems/shift` (accepting optional `stems_shifter` injection on `create_app` for tests, defaulting to `build_shifted_stems`).
  - Update `PackExportManager` to invoke `ensure_white_key_shifted_stems(song_id, self.results_root, include_white_key=False, shift_stems_fn=self._shift_stems_fn)` before exporting.
- `storage_adapter.js`:
  - Update `_collectDeclaredPaths` and `buildOfflineSongObject` to traverse `song.stems.shifted` safely.

- [ ] **Step 4: Run all Python & Node tests to verify GREEN**

Run:
```powershell
.\.venv\Scripts\python.exe -m pianosheet.selftest_pack; if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv\Scripts\python.exe -m pianosheet.selftest_lan; if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv\Scripts\python.exe -m pianosheet.selftest_ui; if ($LASTEXITCODE -ne 0) { exit 1 }
node tools/pwa_builder/test_storage_adapter.js; if ($LASTEXITCODE -ne 0) { exit 1 }
```
Expected: All 4 suites PASS (exit code 0).

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/song_pack.py pianosheet/lan_share.py pianosheet/ui.py pianosheet/ui_static/storage_adapter.js pianosheet/selftest_pack.py pianosheet/selftest_ui.py tools/pwa_builder/test_storage_adapter.js
git commit -m "feat(stems): wire shifted stems API, Schema v1 packager, LAN/export prewarm, and storage adapter"
```

---

### Task 6: Frontend UI, Styles & Full Playback/Solfege Integration (`index.html`, `style.css`, `app.js`)

**Files:**
- Modify: `pianosheet/ui_static/index.html`
- Modify: `pianosheet/ui_static/style.css`
- Modify: `pianosheet/ui_static/app.js`
- Modify: `pianosheet/selftest_ui.py`

**Interfaces:**
- Consumes:
  - `window.PianoSampler` (Task 2)
  - `window.PianoRollEngine` (`handSplitMeta`, `hasMidScoreTempoChange`, `formatMovableKeyBadge`, `solfegeSystem`, `mutedHands`) (Task 3)
  - `POST /api/stems/shift` & `song.stems.shifted[String(semitones)]` (Task 5)
- Produces:
  - DOM markers in `index.html`:
    - `<script src="/static/piano_sampler.js"></script>` before `app.js`
    - `#practice-hand-group` (`button[data-hand="both"]`, `button[data-hand="lh"]`, `button[data-hand="rh"]`) inside `#practice-bar`
    - `#stand-focus-hand-btn` inside `#stand-focus-bar`
    - `#piano-solfege-system-select` (`fixed` / `movable`) and `#piano-solfege-key-badge` inside `#piano-controls`
    - `#hand-legend-lh` and `#hand-legend-rh` spans for muted state indicator
  - `app.js` test/inspection hooks on `window.PianoStudioDebug` (read-only state accessor `getPlaybackState()` returning `{ transportSource, activeAudioMode, handPracticeMode, canSplitHands, samplerPlaying, samplerRate, samplerVoices, stemPlaying, pianoHtmlPlaying, pianoWaPlaying, t, solfegeSystem, activeStemCacheKey }`) for clean Playwright assertions without reaching into private closures.

- [ ] **Step 1: Add failing UI wiring assertions in `pianosheet/selftest_ui.py` (`_test_23_project3_ui_wiring`)**

Assert:
- `index.html` contains `piano_sampler.js` loaded before `app.js`, plus `practice-hand-group`, `stand-focus-hand-btn`, `piano-solfege-system-select`, `piano-solfege-key-badge`, `hand-legend-lh`, `hand-legend-rh`.
- `style.css`, `app.js`, `piano_sampler.js`, `piano_roll.js` contain ZERO `"/static/"` literals.
- `app.js` contains `resolveActiveStemsEntry`, `handPracticeMode`, `piano_sampler`, `pianosheet_solfege_system`, `/api/stems/shift`.

- [ ] **Step 2: Run `selftest_ui` to verify RED failure**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_ui`
Expected: `_test_23_project3_ui_wiring` FAILS.

- [ ] **Step 3: Update `index.html` and `style.css`**

- Add `<script src="/static/piano_sampler.js"></script>` before `<script src="/static/app.js"></script>` in `index.html`.
- Add `#practice-hand-group` in `#practice-bar`, `#stand-focus-hand-btn` in `#stand-focus-bar`, `#piano-solfege-system-select` + `#piano-solfege-key-badge` and IDs `#hand-legend-lh` / `#hand-legend-rh` in `#piano-controls`.
- Style `.hand-legend.is-muted`, `#piano-solfege-key-badge`, `#practice-hand-group` cleanly in `style.css` (touch-friendly `>= 36px` targets, fits iPad Portrait & Landscape with zero horizontal overflow).

- [ ] **Step 4: Wire all 3 subsystems cleanly in `pianosheet/ui_static/app.js`**

1. **Hand Practice Mode & `PianoSampler`**:
   - Instantiate `const pianoSampler = window.PianoSampler?.createSamplerPlayer?.() || null;`.
   - Maintain `handPracticeMode = "both"` (reset to `"both"` on song change; preserved across variant/key switches within same song unless `!canSplitHands`).
   - Implement `syncHandPracticeUi()`: updates active state on `#practice-hand-group`, `#stand-focus-hand-btn` label, disabled states when `!canSplitHands` (with tooltip `"此樂譜無明確左右手雙譜表分軌，僅支援雙手播放"`), `#hand-legend-lh`/`#hand-legend-rh` `.is-muted` + `（靜音）` text, and calls `pianoRoll?.setOptions({ mutedHands: { LH: handPracticeMode === "rh", RH: handPracticeMode === "lh" } })`.
   - Implement `setHandPracticeMode(nextMode)`:
     - Guards `!canSplitHands` when `nextMode !== "both"`.
     - If `transportSource === "stems"` and `nextMode !== "both"`: captures `wasPlaying = stemPlaying` and `curAudioSec = getStemCurrentTime()`, converts to the piano timeline explicitly via `wn = timeToWholeNotes(curAudioSec, "compare")` and `targetPianoSec = window.PianoSampler.wnToPianoSec(wn, currentSyncMap?.bpm || 120)` (never passing raw `stems` seconds directly into `piano` mode), stops stems cleanly, sets `transportSource = "piano"`, updates `audioPiano.currentTime` / `pianoWa.offsetSec` / `samplerOffsetSec` to `targetPianoSec`, shows toast `"已切至合成琴譜單手跟練"`, updates `handPracticeMode = nextMode`, calls `practiceCtrl?.notifyExternalSeek?.(targetPianoSec)`, and if `wasPlaying` resumes immediately via `playActiveTransport()` (**without** re-running Count-in).
     - If `pianoRoll?.hasMidScoreTempoChange?.()` and entering single-hand mode for the current score: shows non-blocking toast `"偵測到曲中速度變化，單手合成採固定 BPM 排程，可能與原音檔略有偏差"` once per score load.
     - If already in `transportSource === "piano"` and currently playing: captures `cur = getActivePlaybackState().t`, stops previous audio source completely (zero overlap), updates `handPracticeMode = nextMode`, aligns `audioPiano.currentTime` / `pianoWa.offsetSec` / `samplerOffsetSec = cur`, calls `practiceCtrl?.notifyExternalSeek?.(cur)`, and immediately resumes new source at `cur` via `playActiveTransport()` (**without** calling `requestPlay()` so Count-in NEVER re-runs).
   - Reverse transition: inside `stemPresets` click handler when switching from single-hand (`piano_sampler`) to `"stems"`, compute `wn = timeToWholeNotes(getActivePlaybackState().t, "piano")` and `stemOffsetSec = wnToAudioSeconds(wn)`, stop `pianoSampler`, reset `handPracticeMode = "both"`, and call `syncHandPracticeUi()`.
   - Integrate `pianoSampler` into `getActivePlaybackState()` (`path: "piano_sampler"`), `prepareActiveTransportForCountIn(reqGen)` (`await pianoSampler.ensureLoaded(ctx)`), `playActiveTransport(opts)`, `pauseActiveTransport()`, `stopAllPlayback(resetToStart)`, `seekActiveTransport(targetSec)`, `isCurrentlyPlaying()`, `speedSelect` change handler (calling `pianoSampler.setRate(spd)` when `pianoSampler.isPlaying()`), and `transportTick()` (A–B loop wrap + ended handler + cursor/roll sync).
2. **White-Key Shifted Stems**:
   - Implement `resolveActiveStemsEntry(song, transposeSemitones)` returning `{ cacheKey, entry, shiftSemitones, pendingShift }`.
   - Key `stemBufferCache` by `${song.song_id}::${cacheKey}`; update `disposeStemBufferCache(songId)` to clear all keys matching `${songId}::*`.
   - Update `renderViewer()` and `renderTransportBar(song, transposeSemitones)`:
     - When `transposeSemitones === 0`, use original `song.stems`.
     - When `transposeSemitones !== 0` and `entry` exists, unlock all 3-stem preset buttons!
     - When `transposeSemitones !== 0` and `pendingShift`:
       - Server mode (`!OFFLINE_PWA`): disable stem buttons temporarily, show `"正在產生白鍵變調分軌..."` in `#stem-status`, deduplicated async `POST /api/stems/shift` -> on success attach to `song.stems.shifted[String(semitones)]` and re-run `renderTransportBar` (and switch to `stems` if `preferredTransportSource === "stems"` and not playing); on failure display clear error message.
       - Offline PWA mode: disable stem buttons with tooltip `"此曲包未含白鍵變調分軌（請於電腦版勾選「含白鍵版」後重新匯出）"`.
   - Switching Original ↔ White Key while stems are playing stops the old-key stems cleanly so old pitch never plays over new score.
3. **Movable-do / Fixed-do Solfege**:
   - Load/persist `solfegeSystem` in `localStorage["pianosheet_solfege_system"]` (default `"fixed"`).
   - Pass `solfegeSystem` and `keyHint: info?.key` to `pianoRoll.setOptions(...)`.
   - Update `#piano-solfege-key-badge` using `PianoRollEngine.formatMovableKeyBadge(pianoRoll.getCurrentKeyInfo())` whenever score loads, solfege mode changes, or playback crosses a mid-song modulation.
4. Expose read-only `window.PianoStudioDebug = { getPlaybackState: ... }` for E2E verification.

- [ ] **Step 5: Run `selftest_ui` and `build_pwa.py --self-test` to verify GREEN**

Run:
```powershell
.\.venv\Scripts\python.exe -m pianosheet.selftest_ui; if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --self-test; if ($LASTEXITCODE -ne 0) { exit 1 }
```
Expected: `23/23 passed` and `SELF-TEST PASS`.

- [ ] **Step 6: Commit**

```powershell
git add pianosheet/ui_static/index.html pianosheet/ui_static/style.css pianosheet/ui_static/app.js pianosheet/selftest_ui.py
git commit -m "feat(ui): integrate hand-mute sampler, white-key shifted stems, and movable-do solfege"
```

---

### Task 7: Offline PWA E2E Verification (`verify_pwa.py`) & Full Regression Gate

**Files:**
- Modify: `tools/pwa_builder/verify_pwa.py`

**Interfaces:**
- Consumes: built `dist/pwa` (`build_pwa.py`), `window.PianoStudioDebug.getPlaybackState()`, DOM controls from Task 6, test `.pianosheet.zip` fixture with `c_am` variant + `stems.shifted` + `b_leadsheet`
- Produces: Comprehensive Playwright offline E2E suite on iPad Landscape (`1024×768`) and Portrait (`768×1024`) at subpath `/pianostudio/` verifying every Project 3 requirement & playback state transition.

- [ ] **Step 1: Extend `tools/pwa_builder/verify_pwa.py` with Project 3 E2E scenarios**

Ensure the test fixture pack used by `verify_pwa.py` includes (or augments a temp copy of the test song pack with) a `c_am` variant (`transpose_semitones != 0`) and matching `stems.shifted` entries + `b_leadsheet`, then verify offline (with `/api/` and `/files/` intercepted as network-aborted):
1. **Single-hand sampler playback + Count-in + A–B loop**:
   - Click `button[data-hand="lh"]` (`只聽左手`) -> verify `#hand-legend-rh` has `.is-muted`, start playback -> verify `PianoStudioDebug.getPlaybackState()` reports `path === "piano_sampler"` & `samplerPlaying === true` & `pianoHtmlPlaying === false` & `stemPlaying === false`, verify Count-in overlay triggers & cancels cleanly, verify A–B loop wrap works in `piano_sampler` path.
2. **Live mid-playback hand switch (`both → lh → rh → both`)**:
   - Play in `both` until `t > 0.25`, click `lh`, assert `t` stays `>= 0.20` (no reset to 0), `#practice-countin-overlay` stays hidden (no count-in re-run), `samplerPlaying === true` and `pianoHtmlPlaying === false` and `pianoWaPlaying === false`; switch `lh → rh` -> continuous `t`, no count-in; switch `rh → both` -> `samplerPlaying === false` and `samplerVoices === 0`.
3. **Single-hand Pause / Resume**:
   - In `lh` mode at `t > 0.3`, click Pause -> record `pausedT`, wait 150ms -> verify `t` stays at `pausedT` and `samplerVoices === 0`; click Play -> verify `t >= pausedT` (resumes from pause point, not 0).
4. **Single-hand live Speed Change (`1.0x → 0.75x`)**:
   - While playing in `lh` at `1.0x`, change `#speed-select` to `0.75` -> assert `PianoStudioDebug.getPlaybackState().samplerRate === 0.75` and `samplerPlaying === true`.
   - Wait `60 ms` for re-anchor, record `(wall0, t0)`, wait `~600 ms`, record `(wall1, t1)` -> assert measured score-time advancement ratio `(t1 - t0) / ((wall1 - wall0) / 1000)` falls within `[0.62, 0.88]` (centered at `0.75`, ruling out stuck `1.0x`), with zero console errors (pitch invariance pinned in `test_piano_sampler.js`).
5. **Single-hand External Seek (measure tap / section jump / slider)**:
   - While playing in `lh`, tap a later measure box -> verify `t` jumps to target measure and `samplerPlaying` continues cleanly without stale voices.
6. **Bidirectional Single-Hand ↔ 3-Stem Switching**:
   - Click 3-stem preset (`去鋼琴練琴`) while in `lh` -> verify `samplerPlaying === false`, `samplerVoices === 0`, `handPracticeMode === "both"`, `#hand-legend-rh` no longer `.is-muted`, `transportSource === "stems"`.
   - Click `只聽右手` while in `stems` -> verify `stemPlaying === false`, `transportSource === "piano"`, `handPracticeMode === "rh"`, toast visible.
7. **Single-staff `b_leadsheet` guard**:
   - Switch to `主旋律簡譜` tab (if present in pack) -> verify `button[data-hand="lh"]` and `button[data-hand="rh"]` and `#stand-focus-hand-btn` are `disabled`, `handPracticeMode === "both"`.
8. **White-key (`c_am`) shifted 3-stem unlock offline**:
   - Switch back to `鋼琴譜` + click `白鍵 (C/Am)` -> verify 3-stem preset buttons are **enabled** (not disabled!) and clicking `去鋼琴練琴` activates `stems` with `activeStemCacheKey` starting with `shift_`.
9. **Movable-do / Fixed-do toggle & persistence**:
   - Switch `#piano-solfege-system-select` to `"movable"` -> verify `#piano-solfege-key-badge` is visible with `"1="` text, `localStorage.getItem("pianosheet_solfege_system") === "movable"`, zero horizontal overflow (`sw <= cw`) on both Landscape & Portrait.

- [ ] **Step 2: Rebuild `dist/pwa` and run the FULL regression test matrix**

Run:
```powershell
node tools/pwa_builder/test_piano_sampler.js; if ($LASTEXITCODE -ne 0) { exit 1 }
node tools/pwa_builder/test_piano_roll.js; if ($LASTEXITCODE -ne 0) { exit 1 }
node tools/pwa_builder/test_practice_tools.js; if ($LASTEXITCODE -ne 0) { exit 1 }
node tools/pwa_builder/test_storage_adapter.js; if ($LASTEXITCODE -ne 0) { exit 1 }
node tools/pwa_builder/test_ipad_polish.js; if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv\Scripts\python.exe -m pianosheet.selftest_stems_shift; if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv\Scripts\python.exe -m pianosheet.selftest_lan; if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv\Scripts\python.exe -m pianosheet.selftest_pack; if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics; if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv\Scripts\python.exe -m pianosheet.ui --self-test; if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv\Scripts\python.exe -m pianosheet.simplify --self-test; if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --out dist\pwa; if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --self-test; if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv\Scripts\python.exe tools\pwa_builder\build_pwa.py --verify; if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv-guide\Scripts\python.exe tools\pwa_builder\verify_pwa.py; if ($LASTEXITCODE -ne 0) { exit 1 }
```
Expected: ALL 15 commands exit 0 with zero console/page errors!

- [ ] **Step 3: Commit**

```powershell
git add tools/pwa_builder/verify_pwa.py
git commit -m "test(pwa): verify Project 3 hand-mute transitions, shifted stems, and movable-do offline"
```
