"""Conservative post-separation denoising for piano note lists."""

from __future__ import annotations

import math
import re
from typing import Iterable

import numpy as np

from pianosheet.common import (
    SLOTS_PER_BEAT,
    ChordEvent,
    MeasureInfo,
)


_NOTE_RE = re.compile(r"^([A-Ga-g])([#b]?)$")
_PC_BY_LETTER = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_MAJOR = {0, 2, 4, 5, 7, 9, 11}
_MINOR = {0, 2, 3, 5, 7, 8, 10}
_HARMONIC_MINOR = {0, 2, 3, 5, 7, 8, 10, 11}


def _tonic_pc(name: str) -> int:
    match = _NOTE_RE.fullmatch(name.strip())
    if match is None:
        raise ValueError(f"Invalid key tonic: {name!r}")
    letter, accidental = match.groups()
    pc = _PC_BY_LETTER[letter.upper()]
    if accidental == "#":
        pc += 1
    elif accidental == "b":
        pc -= 1
    return pc % 12


def _diatonic_pcs(key_tonic: str, key_mode: str) -> tuple[int, set[int]]:
    tonic = _tonic_pc(key_tonic)
    mode = key_mode.strip().lower().replace("_", " ")
    if "harmonic" in mode and "minor" in mode:
        intervals = _HARMONIC_MINOR
    elif mode in {"minor", "min", "m"} or "minor" in mode:
        intervals = _MINOR
    else:
        intervals = _MAJOR
    return tonic, {(tonic + interval) % 12 for interval in intervals}


def _clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _measure_for_time(measures: list[MeasureInfo], start_s: float) -> MeasureInfo | None:
    for measure in measures:
        if measure.start_s <= start_s <= measure.end_s:
            return measure
    return None


def _grid_score(start_s: float, measures: list[MeasureInfo]) -> float:
    measure = _measure_for_time(measures, start_s)
    if measure is None:
        return 0.5
    duration = max(1e-4, measure.end_s - measure.start_s)
    frac_beat = ((start_s - measure.start_s) / duration) * measure.active_ql
    u = frac_beat % 1.0
    grids = (0.0, 0.25, 0.5, 0.75, 1.0, 1.0 / 3.0, 2.0 / 3.0)
    dist_beats = min(abs(u - grid) for grid in grids)
    return _clip(1.0 - dist_beats / 0.125)


def _slot_time(slot: int, measure: MeasureInfo) -> float:
    """Map a global slot to the measure's active musical time span."""
    total = max(1, measure.total_slots)
    active_slots = max(
        1, total - measure.leading_rest_slots - measure.trailing_rest_slots
    )
    local = slot - measure.slot_start - measure.leading_rest_slots
    local = max(0, min(active_slots, local))
    fraction = local / active_slots
    return measure.start_s + fraction * (measure.end_s - measure.start_s)


def _chord_events(
    chords: list[ChordEvent] | None,
    measures: list[MeasureInfo],
    measures_by_index: dict[int, MeasureInfo],
) -> list[tuple[float, set[int]]]:
    if not chords:
        return []

    timed: list[tuple[float, set[int], int]] = []
    for order, event in enumerate(chords):
        if event.chord.is_rest:
            continue
        measure = measures_by_index.get(event.measure_index)
        if measure is None and measures:
            measure = next(
                (
                    item
                    for item in measures
                    if item.slot_start <= event.slot <= item.slot_end
                ),
                measures[0],
            )
        if measure is None:
            continue
        start_s = _slot_time(event.slot, measure)
        pitches = {
            (event.chord.root_pc + interval) % 12
            for interval in event.chord.intervals
        }
        timed.append((start_s, pitches, order))

    timed.sort(key=lambda item: (item[0], item[2]))
    return [(start_s, pitches) for start_s, pitches, _ in timed]


def _active_chord_pcs(
    time_s: float, events: list[tuple[float, set[int]]]
) -> set[int] | None:
    if not events:
        return None
    active: set[int] | None = None
    for start_s, pitches in events:
        if start_s <= time_s + 1e-6:
            active = pitches
        else:
            break
    # Before the first detected chord, use that chord rather than disabling
    # harmonic evidence altogether.
    return events[0][1] if active is None else active


def _harmonic_score(
    pitch_midi: int, diatonic: set[int], chord_pcs: set[int] | None
) -> float:
    pc = pitch_midi % 12
    active_pcs = chord_pcs
    if active_pcs is None:
        return 1.0 if pc in diatonic else 0.25
    if pc in active_pcs:
        return 1.0
    if pc in diatonic:
        return 0.65
    return 0.25


def _is_melody_exempt(note: dict, raw_notes: list[dict]) -> bool:
    if note["pitch_midi"] < 55 or note["velocity"] < 28:
        return False
    start_s = float(note["start_s"])
    simultaneous = [
        other
        for other in raw_notes
        if abs(float(other["start_s"]) - start_s) <= 0.08
    ]
    highest = max(int(other["pitch_midi"]) for other in simultaneous)
    return int(note["pitch_midi"]) == highest


def _stepwise_exempt(
    index: int,
    ordered: list[dict],
    base_kept: set[int],
) -> bool:
    note = ordered[index]
    start_s = float(note["start_s"])
    pitch = int(note["pitch_midi"])
    previous_ok = False
    next_ok = False

    for other_index in base_kept:
        if other_index == index:
            continue
        other = ordered[other_index]
        other_start = float(other["start_s"])
        other_pitch = int(other["pitch_midi"])
        interval = abs(pitch - other_pitch)
        if interval not in (1, 2):
            continue
        if 0.0 < start_s - other_start <= 0.35:
            previous_ok = True
        if 0.0 < other_start - start_s <= 0.35:
            next_ok = True
        if previous_ok and next_ok:
            return True
    return False


def denoise_piano_notes(
    raw_notes: list[dict],
    measures: list[MeasureInfo],
    key_tonic: str,
    key_mode: str,
    chords: list[ChordEvent] | None = None,
    sep_mode: str = "piano",
) -> tuple[list[dict], dict]:
    """Return the original note dictionaries that survive conservative denoising."""
    if not raw_notes:
        return [], {
            "input_notes": 0,
            "kept_notes": 0,
            "dropped_total": 0,
            "dropped_low_conf": 0,
            "dropped_chromatic_weak": 0,
            "exempted_melody": 0,
            "exempted_passing": 0,
            "sep_mode": sep_mode,
        }

    tonic, diatonic = _diatonic_pcs(key_tonic, key_mode)
    mode = key_mode.strip().lower().replace("_", " ")
    is_minor = mode in {"minor", "min", "m", "harmonic", "harmonic minor"} or (
        "minor" in mode
    )
    triad_intervals = (0, 3, 7) if is_minor else (0, 4, 7)
    fallback_pcs = {(tonic + interval) % 12 for interval in triad_intervals}

    velocities = np.asarray([float(note["velocity"]) for note in raw_notes])
    p10 = float(np.percentile(velocities, 10))
    p90 = float(np.percentile(velocities, 90))
    scale = max(1.0, p90 - p10)

    measures_by_index = {measure.index: measure for measure in measures}
    timed_chords = _chord_events(chords, measures, measures_by_index)
    if not timed_chords:
        chord_events: list[tuple[float, set[int]]] = [(0.0, fallback_pcs)]
    else:
        chord_events = timed_chords

    ordered = sorted(
        raw_notes,
        key=lambda note: (
            float(note["start_s"]),
            int(note["pitch_midi"]),
            float(note["end_s"]),
        ),
    )
    identities = {id(note): index for index, note in enumerate(ordered)}

    candidates: dict[int, str] = {}
    for index, note in enumerate(ordered):
        start_s = float(note["start_s"])
        velocity = int(note["velocity"])
        dur_s = max(0.0, float(note["end_s"]) - start_s)
        v_tilde = _clip((velocity - p10) / scale)
        d_tilde = _clip(
            (math.log2(max(dur_s, 0.02)) - math.log2(0.04))
            / (math.log2(0.50) - math.log2(0.04))
        )
        m_grid = _grid_score(start_s, measures)
        chord_pcs = _active_chord_pcs(start_s, chord_events)
        h = _harmonic_score(int(note["pitch_midi"]), diatonic, chord_pcs)
        confidence = (
            0.40 * v_tilde + 0.25 * d_tilde + 0.20 * m_grid + 0.15 * h
        )

        reason: str | None = None
        if sep_mode == "none":
            if confidence < 0.18 and velocity < 28 and dur_s < 0.08:
                reason = "low_conf"
        elif confidence < 0.34:
            reason = "low_conf"
        elif h == 0.25 and velocity < 38 and dur_s < 0.12:
            reason = "chromatic_weak"
        if reason is not None:
            candidates[index] = reason

    melody_exempted: set[int] = set()
    for index in candidates:
        if _is_melody_exempt(ordered[index], ordered):
            melody_exempted.add(index)

    # Only non-candidates and melody-rescued notes can serve as passing-tone
    # neighbors; passing-tone exemptions are deliberately not chained.
    base_kept = {
        index
        for index in range(len(ordered))
        if index not in candidates or index in melody_exempted
    }
    passing_exempted: set[int] = set()
    for index in candidates:
        if index in melody_exempted:
            continue
        if _stepwise_exempt(index, ordered, base_kept):
            passing_exempted.add(index)

    exempted = melody_exempted | passing_exempted
    kept_indices = [
        index for index in range(len(ordered)) if index not in candidates
    ] + sorted(exempted)
    kept_indices = sorted(set(kept_indices))
    kept_notes = [ordered[index] for index in kept_indices]

    dropped_low_conf = sum(
        reason == "low_conf"
        for index, reason in candidates.items()
        if index not in exempted
    )
    dropped_chromatic = sum(
        reason == "chromatic_weak"
        for index, reason in candidates.items()
        if index not in exempted
    )
    dropped_total = dropped_low_conf + dropped_chromatic

    stats = {
        "input_notes": len(raw_notes),
        "kept_notes": len(kept_notes),
        "dropped_total": dropped_total,
        "dropped_low_conf": dropped_low_conf,
        "dropped_chromatic_weak": dropped_chromatic,
        "exempted_melody": len(melody_exempted),
        "exempted_passing": len(passing_exempted),
        "sep_mode": sep_mode,
    }
    return kept_notes, stats
