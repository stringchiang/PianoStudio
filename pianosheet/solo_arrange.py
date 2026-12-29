"""Route A solo piano arrangement engine: hybrid Track A+B fusion & multi-layer texture."""
from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from pianosheet.chords import spell_midi_in_key
from pianosheet.common import (
    MeasureInfo,
    PianoSheetError,
    ScoreNote,
    SongBlueprint,
)

PROFILE_BROKEN_LH_SPAN: dict[str, int] = {
    "solo_novice": 0,
    "solo_beginner": 7,
    "solo_standard": 16,
    "solo_concert": 16,
}

_RH_RANGE_BY_LEVEL: dict[str, tuple[int, int]] = {
    "novice": (60, 79),
    "beginner": (60, 79),
    "standard": (60, 81),
    "concert": (60, 84),
}


@dataclass(frozen=True)
class MeasurePianoConf:
    measure_index: int
    confident: bool
    note_count: int
    mean_velocity: float
    bar_rms_ratio: float | None


@dataclass(frozen=True)
class LowEndGroove:
    signal_source: str  # "band_stem_lowpass_180hz" | "orig_audio_lowpass_180hz" | "unavailable"
    peak_slots: frozenset[int]
    bar_rel_peak_slots: dict[int, list[int]]


@dataclass(frozen=True)
class MelodyBuildResult:
    notes: list[ScoreNote]
    active_melody_onsets: set[int]
    target_topline: dict[int, int]
    bar_sources: dict[int, str]
    solo_source: str
    vocal_bar_count: int
    ins_filled_bar_count: int
    vocal_register_anchor: int | None


def nearest_active_melody_onset(
    slot: int,
    active_onsets: set[int],
    target_topline: dict[int, int],
    window: int = 1,
) -> tuple[int, int] | None:
    """Return (nearest_onset, topline_midi) within ±window; ties pick lower pitch (stricter ceiling)."""
    if slot in active_onsets and slot in target_topline:
        return (slot, target_topline[slot])
    cands = [
        s for s in range(slot - window, slot + window + 1)
        if s in active_onsets and s in target_topline
    ]
    if not cands:
        return None
    best = min(cands, key=lambda s: (abs(s - slot), target_topline[s], s))
    return (best, target_topline[best])


def _load_audio_mono(path: Path, sr: int = 22050) -> tuple[np.ndarray, int] | None:
    if not path.is_file():
        return None
    try:
        import librosa

        y, _ = librosa.load(str(path), sr=sr, mono=True)
        if y.size == 0:
            return None
        return np.asarray(y, dtype=np.float32), sr
    except Exception:
        return None


def _seg_rms(y: np.ndarray, sr: int, start_s: float, end_s: float) -> float:
    i0 = max(0, min(y.size, int(round(start_s * sr))))
    i1 = max(i0, min(y.size, int(round(end_s * sr))))
    if i1 <= i0:
        return 0.0
    seg = y[i0:i1].astype(np.float64)
    return float(np.sqrt(np.mean(seg * seg)))


def compute_measure_piano_confidence(
    measures: list[MeasureInfo],
    track_a_notes: list[ScoreNote],
    piano_wav_path: Path | None,
    audio_path: Path | None,
    ta_rms_ratio: float | None,
    ta_sep_mode: str | None = None,
) -> tuple[dict[int, MeasurePianoConf], bool]:
    """Compute per-bar Track A piano confidence and sparse-aware global bleed guard."""
    p_audio = _load_audio_mono(piano_wav_path) if piano_wav_path is not None else None
    o_audio = _load_audio_mono(audio_path) if audio_path is not None else None
    has_audio = p_audio is not None and o_audio is not None

    confs: dict[int, MeasurePianoConf] = {}
    for m in measures:
        bar_notes = [n for n in track_a_notes if m.slot_start <= n.slot_on < m.slot_end]
        n_cnt = len(bar_notes)
        mean_vel = float(sum(n.velocity for n in bar_notes) / n_cnt) if n_cnt else 0.0
        bar_ratio: float | None = None
        if has_audio:
            py, sr = p_audio  # type: ignore[misc]
            oy, _ = o_audio   # type: ignore[misc]
            p_rms = _seg_rms(py, sr, m.start_s, m.end_s)
            o_rms = _seg_rms(oy, sr, m.start_s, m.end_s)
            bar_ratio = p_rms / max(1e-6, o_rms)

        if bar_ratio is None:
            confident = n_cnt >= 2 and mean_vel >= 32.0
        else:
            confident = (
                n_cnt >= 2
                and mean_vel >= 32.0
                and (bar_ratio >= 0.08 or (n_cnt >= 4 and bar_ratio >= 0.045))
            )
        confs[m.index] = MeasurePianoConf(
            measure_index=m.index,
            confident=confident,
            note_count=n_cnt,
            mean_velocity=mean_vel,
            bar_rms_ratio=bar_ratio,
        )

    # Pure solo-piano input without separation is never blocked by bleed guard
    if ta_sep_mode == "none":
        return confs, False

    global_disabled = False
    if has_audio:
        has_strong_bar = any(
            c.bar_rms_ratio is not None and c.bar_rms_ratio >= 0.15 for c in confs.values()
        )
        if ta_rms_ratio is not None and ta_rms_ratio < 0.03 and not has_strong_bar:
            global_disabled = True
        else:
            active_bars = [
                c for c in confs.values() if c.note_count >= 2 and c.bar_rms_ratio is not None
            ]
            if active_bars:
                ratios = [float(c.bar_rms_ratio) for c in active_bars if c.bar_rms_ratio is not None]
                if ratios and (sum(ratios) / len(ratios)) < 0.12 and max(ratios) < 0.18:
                    global_disabled = True
    elif ta_rms_ratio is not None and ta_rms_ratio < 0.03:
        global_disabled = True

    return confs, global_disabled


def extract_low_end_groove(
    measures: list[MeasureInfo],
    band_mp3_path: Path | None,
    audio_path: Path | None,
) -> LowEndGroove:
    """Extract <180 Hz rhythmic onset peaks using pure numpy.fft.rfft (zero scipy dependency)."""
    if not measures:
        return LowEndGroove("unavailable", frozenset(), {})

    loaded: tuple[np.ndarray, int] | None = None
    src_label = "unavailable"
    if band_mp3_path is not None:
        loaded = _load_audio_mono(band_mp3_path, sr=22050)
        if loaded is not None:
            src_label = "band_stem_lowpass_180hz"
    if loaded is None and audio_path is not None:
        loaded = _load_audio_mono(audio_path, sr=22050)
        if loaded is not None:
            src_label = "orig_audio_lowpass_180hz"
    if loaded is None:
        return LowEndGroove("unavailable", frozenset(), {})

    y, sr = loaded
    n = y.size
    if n < 256:
        return LowEndGroove(src_label, frozenset(), {})

    # Pure numpy FFT zero-phase low-pass mask (< 180 Hz)
    spec = np.fft.rfft(y.astype(np.float64))
    freqs = np.fft.rfftfreq(n, d=1.0 / sr)
    spec[freqs > 180.0] = 0.0
    y_lp = np.fft.irfft(spec, n=n)

    hop = 256  # ~11.6 ms
    frame_len = 512
    n_frames = max(1, (n - frame_len) // hop + 1)
    rms = np.zeros(n_frames, dtype=np.float64)
    for idx in range(n_frames):
        s0 = idx * hop
        seg = y_lp[s0 : s0 + frame_len]
        rms[idx] = np.sqrt(np.mean(seg * seg)) if seg.size else 0.0

    # Half-wave rectified energy flux
    flux = np.zeros_like(rms)
    if n_frames > 1:
        flux[1:] = np.maximum(0.0, rms[1:] - rms[:-1])

    abs_peaks: set[int] = set()
    bar_rel: dict[int, list[int]] = {}
    for m in measures:
        dur_s = m.end_s - m.start_s
        if dur_s <= 1e-4 or m.total_slots <= 0:
            continue
        slot_vals = np.zeros(m.total_slots, dtype=np.float64)
        for rel in range(m.total_slots):
            t_a = m.start_s + (rel / m.total_slots) * dur_s
            t_b = m.start_s + ((rel + 1) / m.total_slots) * dur_s
            f_a = max(0, min(n_frames, int(t_a * sr / hop)))
            f_b = max(f_a + 1, min(n_frames, int(np.ceil(t_b * sr / hop))))
            if f_a < n_frames:
                slot_vals[rel] = float(np.max(flux[f_a:f_b]))
        mean_v = float(np.mean(slot_vals))
        std_v = float(np.std(slot_vals))
        thresh = mean_v + 0.8 * std_v
        if thresh <= 1e-6:
            continue
        rels: list[int] = []
        for rel in range(m.total_slots):
            v = slot_vals[rel]
            if v <= thresh:
                continue
            left = slot_vals[rel - 1] if rel > 0 else 0.0
            right = slot_vals[rel + 1] if rel + 1 < m.total_slots else 0.0
            if v >= left and v >= right:
                rels.append(rel)
                abs_peaks.add(m.slot_start + rel)
        if rels:
            bar_rel[m.index] = rels

    return LowEndGroove(src_label, frozenset(abs_peaks), bar_rel)


def _clamp_segment_octave(notes: list[ScoreNote], lo: int, hi: int) -> None:
    if not notes:
        return
    med_list = sorted(n.midi for n in notes)
    med = med_list[len(med_list) // 2]
    while med > hi - 2:
        for n in notes:
            n.midi -= 12
        med -= 12
    while med < lo + 2:
        for n in notes:
            n.midi += 12
        med += 12
    for n in notes:
        while n.midi > hi and n.midi - 12 >= lo:
            n.midi -= 12
        while n.midi < lo and n.midi + 12 <= hi:
            n.midi += 12


def _dedupe_monophonic(notes: list[ScoreNote]) -> list[ScoreNote]:
    if not notes:
        return []
    by_on: dict[int, ScoreNote] = {}
    for nt in notes:
        prev = by_on.get(nt.slot_on)
        if prev is None or (nt.midi, nt.dur_slots, nt.velocity) > (prev.midi, prev.dur_slots, prev.velocity):
            by_on[nt.slot_on] = nt
    ordered = [by_on[k] for k in sorted(by_on)]
    for i in range(len(ordered) - 1):
        if ordered[i].slot_off > ordered[i + 1].slot_on:
            ordered[i].slot_off = ordered[i + 1].slot_on
    return [n for n in ordered if n.slot_off > n.slot_on]


def build_continuous_melody(
    bp: SongBlueprint,
    track_a_notes: list[ScoreNote] | None,
    level: str,
    piano_conf: dict[int, MeasurePianoConf] | None = None,
    global_disabled: bool = False,
    ta_sep_mode: str | None = None,
) -> MelodyBuildResult:
    """Stitch vocal, instrumental, and confident Track A topline into a continuous RH Voice 1 melody."""
    lo, hi = _RH_RANGE_BY_LEVEL.get(level, (60, 81))
    measures = bp.measures
    if not measures:
        raise PianoSheetError("No valid vocal, instrumental, or confident piano melody source available for solo arrangement")

    has_any_vocal = bool(bp.vocal_notes)
    ta_rh = [n for n in (track_a_notes or []) if n.staff == "RH"]

    bar_sources: dict[int, str] = {}
    vocal_raw: list[ScoreNote] = []
    nonvocal_by_bar: dict[int, list[ScoreNote]] = {}

    for m in measures:
        v_hits = [n for n in bp.vocal_notes if n.slot_on < m.slot_end and n.slot_off > m.slot_start]
        if v_hits:
            bar_sources[m.index] = "vocal"
            continue
        i_hits = [n for n in bp.ins_notes if n.slot_on < m.slot_end and n.slot_off > m.slot_start]
        if i_hits:
            bar_sources[m.index] = "ins"
            nonvocal_by_bar[m.index] = [
                copy.copy(n) for n in i_hits if m.slot_start <= n.slot_on < m.slot_end
            ]
            continue
        ta_hits = [n for n in ta_rh if m.slot_start <= n.slot_on < m.slot_end]
        allow_ta = (
            bool(ta_hits)
            and not global_disabled
            and (
                ta_sep_mode == "none"
                or piano_conf is None
                or (m.index in piano_conf and piano_conf[m.index].confident)
            )
        )
        if allow_ta:
            bar_sources[m.index] = "track_a"
            by_on: dict[int, ScoreNote] = {}
            for nt in ta_hits:
                prev = by_on.get(nt.slot_on)
                if prev is None or (nt.midi, nt.velocity) > (prev.midi, prev.velocity):
                    by_on[nt.slot_on] = nt
            nonvocal_by_bar[m.index] = [copy.copy(by_on[k]) for k in sorted(by_on)]
        else:
            bar_sources[m.index] = "empty"

    # Collect vocal notes (preserving full durations including cross-barline sustains)
    vocal_raw = [copy.copy(n) for n in bp.vocal_notes]
    for n in vocal_raw:
        n.staff = "RH"
        n.voice = 1
        n.pedal_slot_off = None
        n.velocity = max(68, n.velocity)

    # Vocal-only octave clamping so added intro/interlude never shifts vocal register
    vocal_anchor: int | None = None
    if vocal_raw:
        _clamp_segment_octave(vocal_raw, lo, hi)
        vocal_anchor = min(n.midi for n in vocal_raw)

    # Clamp each contiguous non-vocal segment independently
    nonvocal_notes: list[ScoreNote] = []
    seg_acc: list[ScoreNote] = []
    for m in measures:
        src = bar_sources[m.index]
        if src in {"ins", "track_a"}:
            seg_acc.extend(nonvocal_by_bar.get(m.index, []))
        elif seg_acc:
            _clamp_segment_octave(seg_acc, lo, hi)
            nonvocal_notes.extend(seg_acc)
            seg_acc = []
    if seg_acc:
        _clamp_segment_octave(seg_acc, lo, hi)
        nonvocal_notes.extend(seg_acc)

    for n in nonvocal_notes:
        n.staff = "RH"
        n.voice = 1
        n.pedal_slot_off = None
        n.velocity = max(66, n.velocity)

    # Clip non-vocal notes so they never overlap into subsequent vocal entries
    if vocal_raw:
        first_vocal_on = min(n.slot_on for n in vocal_raw)
        vocal_onsets_sorted = sorted(n.slot_on for n in vocal_raw)
        clipped_nv: list[ScoreNote] = []
        for n in nonvocal_notes:
            nxt_v = next((vo for vo in vocal_onsets_sorted if vo > n.slot_on), None)
            if n.slot_on < first_vocal_on and n.slot_off > first_vocal_on:
                n.slot_off = first_vocal_on
            elif nxt_v is not None and n.slot_off > nxt_v:
                n.slot_off = nxt_v
            if n.slot_off > n.slot_on:
                clipped_nv.append(n)
        nonvocal_notes = clipped_nv

    combined = _dedupe_monophonic(sorted(vocal_raw + nonvocal_notes, key=lambda n: (n.slot_on, -n.midi)))
    if not combined:
        raise PianoSheetError(
            "No valid vocal, instrumental, or confident piano melody source available for solo arrangement"
        )

    for n in combined:
        n.spelling = spell_midi_in_key(n.midi, bp.key_tonic, bp.key_mode)
        n.staff = "RH"
        n.voice = 1
        n.pedal_slot_off = None

    active_onsets = {n.slot_on for n in combined}
    topline = {n.slot_on: n.midi for n in combined}
    vocal_bar_count = sum(1 for v in bar_sources.values() if v == "vocal")
    ins_filled_count = sum(1 for v in bar_sources.values() if v in {"ins", "track_a"})
    solo_source = "track_b_vocal" if has_any_vocal else "track_a_topline"

    return MelodyBuildResult(
        notes=combined,
        active_melody_onsets=active_onsets,
        target_topline=topline,
        bar_sources=bar_sources,
        solo_source=solo_source,
        vocal_bar_count=vocal_bar_count,
        ins_filled_bar_count=ins_filled_count,
        vocal_register_anchor=vocal_anchor,
    )


def _find_measure(slot: int, measures: list[MeasureInfo]) -> MeasureInfo | None:
    for m in measures:
        if m.slot_start <= slot < m.slot_end:
            return m
    return None


def coalesce_repeated_melody_notes(
    melody_notes: list[ScoreNote],
    measures: list[MeasureInfo],
) -> tuple[list[ScoreNote], int, dict[int, int]]:
    """Conservatively coalesce weak-subdivision repeated same-pitch short melody hits."""
    if not melody_notes:
        return [], 0, {}

    ordered = [copy.copy(n) for n in sorted(melody_notes, key=lambda n: (n.slot_on, -n.midi))]
    out: list[ScoreNote] = [ordered[0]]
    coalesced_count = 0
    coalesce_map: dict[int, int] = {}
    same_pitch_beat_hits = 1

    for cur in ordered[1:]:
        prev = out[-1]
        m_prev = _find_measure(prev.slot_on, measures)
        m_cur = _find_measure(cur.slot_on, measures)

        same_bar = m_prev is not None and m_cur is not None and m_prev.index == m_cur.index
        gap = cur.slot_on - prev.slot_off
        merged_dur = cur.slot_off - prev.slot_on

        if same_bar and prev.midi == cur.midi and (0 <= gap <= 1) and cur.slot_on // 4 == prev.slot_on // 4:
            same_pitch_beat_hits += 1
        else:
            same_pitch_beat_hits = 1

        can_merge = False
        if same_bar and m_cur is not None and prev.midi == cur.midi and 0 <= gap <= 1:
            rel = cur.slot_on - m_cur.active_slot_start
            half_bar = max(2, m_cur.total_slots // 2)
            is_strong = (rel == 0) or (rel == half_bar)
            weak_sub = (rel % 2 == 1) or (same_pitch_beat_hits >= 3 and rel % 4 == 2)
            if not is_strong and weak_sub and cur.dur_slots <= 2 and merged_dur <= 4:
                can_merge = True

        if can_merge:
            prev.slot_off = max(prev.slot_off, cur.slot_off)
            prev.velocity = max(prev.velocity, cur.velocity)
            coalesced_count += 1
            coalesce_map[cur.slot_on] = prev.slot_on
        else:
            out.append(cur)

    return out, coalesced_count, coalesce_map
