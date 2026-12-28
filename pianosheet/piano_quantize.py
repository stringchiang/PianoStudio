"""Piano beat-grid builder, K-S key estimator, and 16th-note quantization (Track A)."""
from __future__ import annotations

import json
import statistics
from pathlib import Path

from pianosheet.common import (
    SLOTS_PER_BEAT,
    ChordEvent,
    MeasureInfo,
    ScoreNote,
    SectionMarker,
    detect_torch_device,
)
from pianosheet.ss2_adapter import load_blueprint_from_ss2, time_to_slot

KS_MAJOR = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)
KS_MINOR = (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)
TONIC_NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")


def estimate_key_from_notes(raw_notes: list[dict]) -> tuple[str, str, float]:
    """Krumhansl-Schmuckler key estimation weighted by duration * velocity."""
    import numpy as np

    if not raw_notes:
        return "C", "major", 0.0
    chroma = np.zeros(12, dtype=np.float64)
    for n in raw_notes:
        dur = max(0.0, float(n["end_s"]) - float(n["start_s"]))
        vel = max(1, int(n.get("velocity", 80))) / 127.0
        chroma[int(n["pitch_midi"]) % 12] += dur * vel
    if chroma.sum() <= 1e-9:
        return "C", "major", 0.0

    def pearson(a: np.ndarray, b: np.ndarray) -> float:
        ac = a - a.mean()
        bc = b - b.mean()
        denom = float(np.linalg.norm(ac) * np.linalg.norm(bc))
        return float(np.dot(ac, bc) / denom) if denom > 1e-12 else 0.0

    ranked: list[tuple[float, str, str]] = []
    for mode, prof in (("major", KS_MAJOR), ("minor", KS_MINOR)):
        pv = np.asarray(prof, dtype=np.float64)
        for pc in range(12):
            ranked.append((pearson(chroma, np.roll(pv, pc)), TONIC_NAMES[pc], mode))
    ranked.sort(key=lambda x: (-x[0], x[1], x[2]))
    margin = round(ranked[0][0] - ranked[1][0], 4)
    return ranked[0][1], ranked[0][2], margin


def build_measures_from_beats(
    beats: list[float],
    downbeats: list[float],
    end_s: float,
) -> tuple[list[MeasureInfo], float, int, int, str]:
    """Build clean non-degenerate MeasureInfo list from beat/downbeat timestamps.

    Guards against Beat This! half-speed/broken downbeat locks (e.g., Beethoven mvt1
    median 1 beat/bar) by falling back to uniform 4/4 grouping of actual beats.
    """
    clean_beats = sorted({float(b) for b in beats if float(b) >= 0.0})
    if len(clean_beats) < 2:
        # Minimal fallback at 120 BPM
        dur = max(2.0, end_s)
        n_bars = max(1, int((dur + 1.999) // 2.0))
        measures = [
            MeasureInfo(i, i * 2.0, (i + 1) * 2.0, i * 16, (i + 1) * 16, 0, 0, 4, 4, "")
            for i in range(n_bars)
        ]
        return measures, 120.0, 4, 4, "fallback_120bpm"

    ibis = [b - a for a, b in zip(clean_beats, clean_beats[1:]) if b - a > 0.08]
    med_ibi = float(statistics.median(ibis)) if ibis else 0.5
    bpm = max(30.0, min(260.0, round(60.0 / med_ibi, 1)))

    # Map downbeats to nearest beat indices and check median beats per bar
    use_downbeats = False
    meter_num = 4
    db_indices: list[int] = []
    if len(downbeats) >= 2:
        for t in sorted(float(d) for d in downbeats):
            j = min(range(len(clean_beats)), key=lambda idx: abs(clean_beats[idx] - t))
            if not db_indices or j > db_indices[-1]:
                db_indices.append(j)
        if len(db_indices) >= 2:
            diffs = [b - a for a, b in zip(db_indices, db_indices[1:])]
            med_bpb = float(statistics.median(diffs))
            cand_ts = int(round(med_bpb))
            if cand_ts in (2, 3, 4, 6) and all(1 <= d <= cand_ts + 2 for d in diffs):
                # Require majority of bars to actually match cand_ts
                match_ratio = sum(1 for d in diffs if d == cand_ts) / len(diffs)
                if match_ratio >= 0.7:
                    meter_num = cand_ts
                    use_downbeats = True

    bar_slots = meter_num * SLOTS_PER_BEAT
    if use_downbeats:
        boundaries = [db_indices[0]]
        for idx in db_indices[1:]:
            if idx > boundaries[-1]:
                boundaries.append(idx)
        grid_mode = "beat_this_downbeats"
    else:
        meter_num = 4
        bar_slots = 16
        boundaries = list(range(0, len(clean_beats), meter_num))
        grid_mode = "beat_this_uniform_4_4"

    # Extend boundary timestamps to cover tail notes
    bar_starts = [clean_beats[i] for i in boundaries]
    while bar_starts[-1] + meter_num * med_ibi < end_s - 0.1:
        bar_starts.append(bar_starts[-1] + meter_num * med_ibi)
    # Add final bar end
    bar_end_last = max(end_s, bar_starts[-1] + meter_num * med_ibi)

    measures: list[MeasureInfo] = []
    slot_cursor = 0
    m_idx = 0
    if use_downbeats and db_indices[0] > 0:
        pickup_beats = db_indices[0]
        pickup_slots = max(1, pickup_beats * SLOTS_PER_BEAT)
        measures.append(
            MeasureInfo(
                index=m_idx,
                start_s=round(clean_beats[0], 4),
                end_s=round(bar_starts[0], 4),
                slot_start=0,
                slot_end=pickup_slots,
                leading_rest_slots=0,
                trailing_rest_slots=0,
                meter_num=meter_num,
                meter_den=4,
                structure="",
            )
        )
        slot_cursor = pickup_slots
        m_idx += 1

    for k, t_start in enumerate(bar_starts):
        t_end = bar_starts[k + 1] if k + 1 < len(bar_starts) else bar_end_last
        if t_end <= t_start + 1e-4:
            t_end = t_start + meter_num * med_ibi
        measures.append(
            MeasureInfo(
                index=m_idx,
                start_s=round(t_start, 4),
                end_s=round(t_end, 4),
                slot_start=slot_cursor,
                slot_end=slot_cursor + bar_slots,
                leading_rest_slots=0,
                trailing_rest_slots=0,
                meter_num=meter_num,
                meter_den=4,
                structure="",
            )
        )
        slot_cursor += bar_slots
        m_idx += 1
    return measures, bpm, meter_num, 4, grid_mode


def _run_beat_this_fallback(audio_path: Path) -> tuple[list[float], list[float]]:
    from beat_this.inference import File2Beats

    f2b = File2Beats(checkpoint_path="final0", device=detect_torch_device("auto"), dbn=False)
    beats, downbeats = f2b(str(audio_path))
    return [float(b) for b in beats], [float(d) for d in downbeats]


def build_measures_for_track_a(
    song_id: str,
    audio_path: Path,
    raw_notes: list[dict],
    ss2_dir: Path | None = None,
    stage0_json: Path | None = None,
) -> tuple[
    list[MeasureInfo],
    float,
    int,
    int,
    str,
    str,
    float | None,
    list[SectionMarker],
    list[ChordEvent],
    str,
]:
    """Build grid, BPM, meter, key, optional sections/chords for Track A."""
    last_end = max([float(n["end_s"]) for n in raw_notes] or [2.0])

    # Source 1: SheetSage2 measures/key/sections/chords (preferred for pop/mixed songs)
    if ss2_dir is not None and (ss2_dir / "playback.json").is_file() and (ss2_dir / "events.json").is_file():
        bp = load_blueprint_from_ss2(song_id, ss2_dir, audio_path=audio_path)
        return (
            bp.measures,
            bp.bpm,
            bp.meter_num,
            bp.meter_den,
            bp.key_tonic,
            bp.key_mode,
            None,
            bp.sections,
            bp.chords,
            "sheetsage2",
        )

    # Source 2: stage0 JSON beats/downbeats or Beat This!
    if stage0_json is not None and stage0_json.is_file():
        data = json.loads(stage0_json.read_text(encoding="utf-8"))
        beats = [float(b) for b in data.get("beats", [])]
        downbeats = [float(d) for d in data.get("downbeats", [])]
        src_prefix = "stage0_json"
    else:
        beats, downbeats = _run_beat_this_fallback(audio_path)
        src_prefix = "beat_this"

    measures, bpm, m_num, m_den, grid_mode = build_measures_from_beats(beats, downbeats, end_s=last_end)
    tonic, mode, margin = estimate_key_from_notes(raw_notes)
    return measures, bpm, m_num, m_den, tonic, mode, margin, [], [], f"{src_prefix}:{grid_mode}"


def quantize_piano_notes(
    raw_notes: list[dict],
    measures: list[MeasureInfo],
    max_polyphony_per_onset: int = 8,
    max_dur_bars: int = 2,
) -> tuple[list[ScoreNote], dict]:
    """Quantize expressive piano note events onto the 16th-note grid cleanly."""
    if not raw_notes or not measures:
        return [], {"input_notes": len(raw_notes), "output_notes": 0, "dropped_polyphony": 0, "deduped": 0}

    max_slot = measures[-1].slot_end
    bar_slots = max(4, measures[0].total_slots)
    dur_cap = max(bar_slots, max_dur_bars * bar_slots)

    # Map to slots and deduplicate identical (slot_on, midi)
    dedup: dict[tuple[int, int], ScoreNote] = {}
    deduped_cnt = 0
    for n in raw_notes:
        on = time_to_slot(float(n["start_s"]), measures)
        off = time_to_slot(float(n["end_s"]), measures)
        on = max(0, min(max_slot - 1, on))
        off = max(on + 1, min(max_slot, min(on + dur_cap, off)))
        pedal_slot_off: int | None = None
        if n.get("pedal_end_s") is not None and float(n["pedal_end_s"]) > float(n["end_s"]):
            p_off = time_to_slot(float(n["pedal_end_s"]), measures)
            p_off = max(off, min(max_slot, min(on + dur_cap, p_off)))
            if p_off > off:
                pedal_slot_off = p_off
        midi = int(n["pitch_midi"])
        vel = max(1, min(127, int(n.get("velocity", 80))))
        key = (on, midi)
        if key in dedup:
            deduped_cnt += 1
            prev = dedup[key]
            best_p_off = max(
                [x for x in (prev.pedal_slot_off, pedal_slot_off) if x is not None],
                default=None,
            )
            if vel > prev.velocity or (vel == prev.velocity and off > prev.slot_off):
                dedup[key] = ScoreNote(
                    on, off, midi, staff="RH", velocity=vel, source="detected",
                    pedal_slot_off=(best_p_off if best_p_off is not None and best_p_off > off else None),
                )
            elif best_p_off is not None and best_p_off > prev.slot_off:
                prev.pedal_slot_off = best_p_off
        else:
            dedup[key] = ScoreNote(
                on, off, midi, staff="RH", velocity=vel, source="detected",
                pedal_slot_off=pedal_slot_off,
            )

    # Limit simultaneous polyphony per onset (keep lowest + highest + strongest remaining)
    by_onset: dict[int, list[ScoreNote]] = {}
    for nt in dedup.values():
        by_onset.setdefault(nt.slot_on, []).append(nt)

    kept: list[ScoreNote] = []
    dropped_poly = 0
    for slot_on in sorted(by_onset):
        grp = sorted(by_onset[slot_on], key=lambda x: x.midi)
        if len(grp) > max_polyphony_per_onset:
            low = grp[0]
            high = grp[-1]
            middle = sorted(grp[1:-1], key=lambda x: (-x.velocity, -x.dur_slots, x.midi))
            chosen = [low, high] + middle[: max_polyphony_per_onset - 2]
            dropped_poly += len(grp) - len(chosen)
            grp = sorted(chosen, key=lambda x: x.midi)
        kept.extend(grp)

    # Truncate same-pitch overlaps so no pitch overlaps itself
    by_pitch: dict[int, list[ScoreNote]] = {}
    for nt in kept:
        by_pitch.setdefault(nt.midi, []).append(nt)
    cleaned: list[ScoreNote] = []
    truncated_cnt = 0
    for _midi, grp in by_pitch.items():
        grp.sort(key=lambda x: (x.slot_on, x.slot_off))
        for i, nt in enumerate(grp):
            if i + 1 < len(grp):
                nxt_on = grp[i + 1].slot_on
                if nt.slot_off > nxt_on:
                    nt.slot_off = nxt_on
                    truncated_cnt += 1
                if nt.pedal_slot_off is not None:
                    nt.pedal_slot_off = min(nt.pedal_slot_off, nxt_on)
                    if nt.pedal_slot_off <= nt.slot_off:
                        nt.pedal_slot_off = None
            if nt.slot_off > nt.slot_on:
                cleaned.append(nt)

    cleaned.sort(key=lambda x: (x.slot_on, x.midi))
    stats = {
        "input_notes": len(raw_notes),
        "output_notes": len(cleaned),
        "deduped": deduped_cnt,
        "dropped_polyphony": dropped_poly,
        "truncated_same_pitch": truncated_cnt,
    }
    return cleaned, stats
