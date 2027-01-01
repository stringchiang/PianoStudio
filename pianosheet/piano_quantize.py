"""Piano beat-grid builder, K-S key estimator, and 16th-note quantization (Track A)."""
from __future__ import annotations

from bisect import bisect_right
from fractions import Fraction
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
    note_onsets_s: list[float] | None = None,
    enable_compound_6_8: bool = False,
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
    meter_den = 4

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

    # A fast six-beat downbeat cycle can represent either 6/4 or compound 6/8.
    # Only the onset histogram can authorize the latter; there is deliberately no
    # duration-based or fallback promotion to 6/8.
    if (
        enable_compound_6_8
        and use_downbeats
        and meter_num == 6
        and med_ibi <= 0.38
        and note_onsets_s is not None
    ):
        counts = [0, 0, 0, 0, 0, 0]
        for k in range(len(db_indices) - 1):
            first = db_indices[k]
            second = db_indices[k + 1]
            if second - first != 6:
                continue
            bar_start = clean_beats[first]
            bar_end = clean_beats[second]
            bar_beats = clean_beats[first:second]
            for onset in note_onsets_s:
                t = float(onset)
                if not (bar_start <= t < bar_end):
                    continue
                offset = min(range(6), key=lambda j: abs(bar_beats[j] - t))
                counts[offset] += 1

        if sum(counts) >= 6:
            eighth_weight = (counts[0] + counts[3]) / 2.0
            quarter_weight = (counts[0] + counts[2] + counts[4]) / 3.0
            if (
                eighth_weight > 1.25 * quarter_weight
                and counts[3] > counts[2]
                and counts[3] > counts[4]
            ):
                meter_den = 8
                # In compound 6/8 med_ibi is an eighth-note duration, so 30/ibi
                # is the corresponding quarter-note BPM.
                bpm = max(30.0, min(260.0, round(30.0 / med_ibi, 1)))

    slots_per_beat_unit = 2 if meter_den == 8 else SLOTS_PER_BEAT
    bar_slots = meter_num * slots_per_beat_unit
    if use_downbeats:
        boundaries = [db_indices[0]]
        for idx in db_indices[1:]:
            if idx > boundaries[-1]:
                boundaries.append(idx)
        grid_mode = "beat_this_downbeats"
    else:
        meter_num = 4
        meter_den = 4
        slots_per_beat_unit = SLOTS_PER_BEAT
        bar_slots = meter_num * slots_per_beat_unit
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
        pickup_slots = max(1, pickup_beats * slots_per_beat_unit)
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
                meter_den=meter_den,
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
                meter_den=meter_den,
                structure="",
            )
        )
        slot_cursor += bar_slots
        m_idx += 1
    return measures, bpm, meter_num, meter_den, grid_mode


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
    enable_compound_6_8: bool = False,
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

    note_onsets_s = [float(n["start_s"]) for n in raw_notes]
    measures, bpm, m_num, m_den, grid_mode = build_measures_from_beats(
        beats,
        downbeats,
        end_s=last_end,
        note_onsets_s=note_onsets_s,
        enable_compound_6_8=enable_compound_6_8,
    )
    tonic, mode, margin = estimate_key_from_notes(raw_notes)
    return measures, bpm, m_num, m_den, tonic, mode, margin, [], [], f"{src_prefix}:{grid_mode}"


def _measure_at_time(measures: list[MeasureInfo], t: float) -> MeasureInfo | None:
    for measure in measures:
        if measure.start_s - 1e-6 <= t < measure.end_s - 1e-6:
            return measure
    if measures and measures[0].start_s - 1e-6 <= t <= measures[0].end_s + 1e-6:
        return measures[0]
    return None


def _near_rolled_end(note: dict, max_end: float) -> bool:
    start = float(note["start_s"])
    end = float(note["end_s"])
    # Accept when the note overlaps the active cluster OR ends within 0.10s of max_end.
    return start < max_end or end >= max_end - 0.10


def _fold_rolled_chords(raw_notes: list[dict], measures: list[MeasureInfo]) -> list[dict]:
    """Mark short, monotonic, sustained note sweeps as rolled chords."""
    notes = [dict(n) for n in raw_notes]
    notes.sort(
        key=lambda n: (
            float(n["start_s"]),
            int(n["pitch_midi"]),
            float(n["end_s"]),
        )
    )
    next_group_id = 1
    i = 0
    while i < len(notes):
        measure = _measure_at_time(measures, float(notes[i]["start_s"]))
        if measure is None or measure.active_ql <= 0:
            i += 1
            continue

        t_beat = max(0.2, (measure.end_s - measure.start_s) / measure.active_ql)
        step_thresh = min(0.085, 0.16 * t_beat)
        span_max = min(0.240, 0.45 * t_beat)

        # Find the whole consecutive-onset run before applying the total-span
        # restriction.  In particular, a five-note sweep that is too wide must
        # not leave a valid-looking three-note prefix to be folded accidentally.
        run_end = i + 1
        max_end = float(notes[i]["end_s"])
        while run_end < len(notes):
            nxt = notes[run_end]
            previous = notes[run_end - 1]
            if float(nxt["start_s"]) - float(previous["start_s"]) > step_thresh:
                break
            if not _near_rolled_end(nxt, max_end):
                break
            run_end += 1
            max_end = max(max_end, float(nxt["end_s"]))

        run = notes[i:run_end]
        total_span = float(run[-1]["start_s"]) - float(run[0]["start_s"])
        if len(run) >= 3 and total_span > span_max:
            i = run_end
            continue

        grp = run
        accepted = len(grp) >= 3
        if accepted:
            pitches = [int(n["pitch_midi"]) for n in grp]
            starts = [float(n["start_s"]) for n in grp]
            accepted = (
                max(pitches) - min(pitches) <= 16
                and all(
                    starts[j + 1] - starts[j] <= step_thresh
                    for j in range(len(grp) - 1)
                )
                and starts[-1] - starts[0] <= span_max
                and len(set(pitches)) == len(pitches)
                and all(_near_rolled_end(n, max_end) for n in grp)
            )
            ascending = all(pitches[j + 1] > pitches[j] for j in range(len(grp) - 1))
            descending = all(pitches[j + 1] < pitches[j] for j in range(len(grp) - 1))
            accepted = accepted and (ascending or descending)

        if not accepted:
            i += 1
            continue

        direction = "normal" if ascending else "down"
        anchor = float(grp[0]["start_s"])
        grid_anchor = round(anchor * 4.0)
        grid_time = grid_anchor / 4.0
        top = max(grp, key=lambda n: int(n["pitch_midi"]))
        top_start = float(top["start_s"])
        if abs(top_start - grid_time) < abs(anchor - grid_time):
            anchor = top_start
            grid_anchor = round(anchor * 4.0)
            grid_time = grid_anchor / 4.0
        # Prefer a nearby 16th grid point when one is available; otherwise retain
        # the exact earliest onset as the anchor.
        anchor = grid_time if abs(anchor - grid_time) <= 0.03 else anchor

        for note in grp:
            note["start_s"] = anchor
            note["arpeggiate"] = True
            note["arpeggiate_dir"] = direction
            note["rolled_group_id"] = next_group_id
        next_group_id += 1
        i = run_end

    return notes


def _detect_and_quantize_beat_triplets(
    raw_notes: list[dict],
    measures: list[MeasureInfo],
) -> list[dict]:
    """Annotate notes in locally convincing quarter-note beat triplets."""
    notes = [dict(n) for n in raw_notes]
    by_measure: list[tuple[MeasureInfo, list[dict]]] = []
    for measure in measures:
        if measure.meter_den != 4 or measure.meter_num not in (2, 3, 4):
            continue
        if measure.active_ql <= 0 or measure.total_slots <= 0:
            continue
        by_measure.append((measure, [n for n in notes if not n.get("arpeggiate", False)]))

    for measure, candidates in by_measure:
        beat_slots = SLOTS_PER_BEAT
        if beat_slots <= 0:
            continue
        seconds_per_slot = (measure.end_s - measure.start_s) / max(1, measure.total_slots)
        for b_start in range(measure.slot_start, measure.slot_end, beat_slots):
            t0 = measure.start_s + (b_start - measure.slot_start) * seconds_per_slot
            t1 = t0 + seconds_per_slot * beat_slots
            if t1 <= t0:
                continue
            t_beat = t1 - t0
            beat_notes = [
                n
                for n in candidates
                if not n.get("arpeggiate", False)
                and t0 - 1e-6 <= float(n["start_s"]) < t1 - 1e-6
            ]
            if not beat_notes:
                continue

            # Long sustained notes make local triplet onset evidence unreliable.
            if any(
                float(n["end_s"]) - float(n["start_s"]) > 1.25 * t_beat
                for n in beat_notes
            ):
                continue

            positioned = [
                (n, (float(n["start_s"]) - t0) / t_beat)
                for n in beat_notes
            ]
            onsets: list[float] = []
            for _note, u in sorted(positioned, key=lambda item: item[1]):
                if not onsets or abs(u - onsets[-1]) > 0.04:
                    onsets.append(u)

            if len(onsets) < 2:
                continue
            if not any(min(abs(u - 1.0 / 3.0), abs(u - 2.0 / 3.0)) <= 0.12 for u in onsets):
                continue

            def fit(points: tuple[float, ...]) -> tuple[float, float]:
                squared = []
                errors = []
                for u in onsets:
                    nearest = min(points, key=lambda p: abs(u - p))
                    error = abs(u - nearest)
                    errors.append(error)
                    squared.append(error * error)
                return statistics.mean(squared), max(errors)

            mse_4, _max_err_4 = fit((0.0, 0.25, 0.5, 0.75, 1.0))
            mse_3, max_err_3 = fit((0.0, 1.0 / 3.0, 2.0 / 3.0, 1.0))
            if not (mse_3 < 0.45 * mse_4 and max_err_3 <= 0.10):
                continue

            # Reject if an earlier non-rolled note sustains into this beat (avoids mixed 16th+triplet overlap)
            if any(
                not n.get("arpeggiate", False)
                and float(n["start_s"]) < t0 - 1e-6
                and float(n["end_s"]) > t0 + 1e-6
                for n in candidates
            ):
                continue

            triplet_points = (0.0, 1.0 / 3.0, 2.0 / 3.0, 1.0)
            if any(min(range(4), key=lambda j: abs(u - triplet_points[j])) == 3 for _n, u in positioned):
                continue
            for note, u in positioned:
                nearest_idx = min(range(4), key=lambda j: abs(u - triplet_points[j]))
                sub_on = nearest_idx
                dur_beats = (float(note["end_s"]) - float(note["start_s"])) / t_beat
                sub_dur = max(1, min(3 - sub_on, int(round(dur_beats * 3))))
                note["tuplet_beat_slot"] = b_start
                note["tuplet_sub_on"] = sub_on
                note["tuplet_sub_dur"] = sub_dur
                note["tuplet_ratio"] = (3, 2)
                note["_forced_slot_on"] = b_start + round(sub_on * 4.0 / 3.0)
                note["_forced_slot_off"] = max(
                    note["_forced_slot_on"] + 1,
                    min(
                        b_start + 4,
                        b_start + round((sub_on + sub_dur) * 4.0 / 3.0),
                    ),
                )

    return notes


def _score_note_fields(note: ScoreNote, source: dict) -> dict:
    """Read optional expression metadata without changing legacy input behavior."""
    return {
        "reason": source.get("reason"),
        "spelling": source.get("spelling"),
        "voice": int(source.get("voice", 1)),
        "fingering": (
            int(source["fingering"]) if source.get("fingering") is not None else None
        ),
        "arpeggiate": bool(source.get("arpeggiate", False)),
        "arpeggiate_dir": source.get("arpeggiate_dir"),
        "rolled_group_id": (
            int(source["rolled_group_id"])
            if source.get("rolled_group_id") is not None
            else None
        ),
        "tuplet_beat_slot": (
            int(source["tuplet_beat_slot"])
            if source.get("tuplet_beat_slot") is not None
            else None
        ),
        "tuplet_sub_on": (
            int(source["tuplet_sub_on"])
            if source.get("tuplet_sub_on") is not None
            else None
        ),
        "tuplet_sub_dur": (
            int(source["tuplet_sub_dur"])
            if source.get("tuplet_sub_dur") is not None
            else None
        ),
        "tuplet_ratio": (
            tuple(source["tuplet_ratio"])
            if source.get("tuplet_ratio") is not None
            else None
        ),
    }


def _merge_score_note_fields(
    current: ScoreNote,
    incoming: ScoreNote,
    prefer_incoming: bool,
) -> None:
    """Keep expression fields when dedup chooses either the old or new note."""
    if prefer_incoming:
        for field in (
            "reason",
            "spelling",
            "voice",
            "fingering",
            "arpeggiate",
            "arpeggiate_dir",
            "rolled_group_id",
            "tuplet_beat_slot",
            "tuplet_sub_on",
            "tuplet_sub_dur",
            "tuplet_ratio",
        ):
            value = getattr(incoming, field)
            if value is not None and value is not False:
                setattr(current, field, value)
    else:
        for field in (
            "reason",
            "spelling",
            "fingering",
            "arpeggiate_dir",
            "rolled_group_id",
            "tuplet_beat_slot",
            "tuplet_sub_on",
            "tuplet_sub_dur",
            "tuplet_ratio",
        ):
            value = getattr(incoming, field)
            if value is not None:
                setattr(current, field, value)
        if incoming.voice != 1:
            current.voice = incoming.voice
        if incoming.arpeggiate:
            current.arpeggiate = True


def _unify_rolled_offsets(notes: list[ScoreNote]) -> None:
    groups: dict[int, list[ScoreNote]] = {}
    for note in notes:
        if note.rolled_group_id is not None:
            groups.setdefault(note.rolled_group_id, []).append(note)
    for group in groups.values():
        if len(group) < 2:
            continue
        slot_on = group[0].slot_on
        unified_off = max(slot_on + 1, min(n.slot_off for n in group))
        for note in group:
            note.slot_on = slot_on
            note.slot_off = unified_off


def quantize_piano_notes(
    raw_notes: list[dict],
    measures: list[MeasureInfo],
    max_polyphony_per_onset: int = 8,
    max_dur_bars: int = 2,
    enable_rolled_chords: bool = False,
    enable_local_triplets: bool = False,
) -> tuple[list[ScoreNote], dict]:
    """Quantize expressive piano note events onto the 16th-note grid cleanly."""
    empty_stats = {
        "input_notes": len(raw_notes),
        "output_notes": 0,
        "dropped_polyphony": 0,
        "deduped": 0,
        "rolled_chords": 0,
        "rolled_notes": 0,
        "triplet_beats": 0,
        "triplet_notes": 0,
    }
    if not raw_notes or not measures:
        return [], empty_stats

    notes = raw_notes
    if enable_rolled_chords:
        notes = _fold_rolled_chords(notes, measures)
    if enable_local_triplets:
        notes = _detect_and_quantize_beat_triplets(notes, measures)

    max_slot = measures[-1].slot_end
    measure_starts = [m.slot_start for m in measures]

    def _local_dur_cap(slot_on: int) -> int:
        m_idx = max(0, min(len(measures) - 1, bisect_right(measure_starts, slot_on) - 1))
        window = measures[m_idx : m_idx + max(1, max_dur_bars)]
        local_bar_slots = max(4, max((m.total_slots for m in window), default=4))
        return max(local_bar_slots, max_dur_bars * local_bar_slots)

    # Map to slots and deduplicate identical (slot_on, midi)
    dedup: dict[tuple[int, int], ScoreNote] = {}
    deduped_cnt = 0
    for n in notes:
        forced_on = n.get("_forced_slot_on")
        forced_off = n.get("_forced_slot_off")
        if forced_on is not None and forced_off is not None:
            on = int(forced_on)
            off = int(forced_off)
        else:
            on = time_to_slot(float(n["start_s"]), measures)
            off = time_to_slot(float(n["end_s"]), measures)
        on = max(0, min(max_slot - 1, on))
        dur_cap = _local_dur_cap(on)
        off = max(on + 1, min(max_slot, min(on + dur_cap, off)))
        pedal_slot_off: int | None = None
        if n.get("pedal_end_s") is not None and float(n["pedal_end_s"]) > float(n["end_s"]):
            p_off = time_to_slot(float(n["pedal_end_s"]), measures)
            p_off = max(off, min(max_slot, min(on + dur_cap, p_off)))
            if p_off > off:
                pedal_slot_off = p_off
        midi = int(n["pitch_midi"])
        vel = max(1, min(127, int(n.get("velocity", 80))))
        extra = _score_note_fields(ScoreNote(on, off, midi, staff="RH"), n)
        key = (on, midi)
        if key in dedup:
            deduped_cnt += 1
            prev = dedup[key]
            best_p_off = max(
                [x for x in (prev.pedal_slot_off, pedal_slot_off) if x is not None],
                default=None,
            )
            incoming = ScoreNote(
                on,
                off,
                midi,
                staff="RH",
                velocity=vel,
                source="detected",
                pedal_slot_off=(
                    best_p_off
                    if best_p_off is not None and best_p_off > off
                    else None
                ),
                **extra,
            )
            choose_incoming = vel > prev.velocity or (
                vel == prev.velocity and off > prev.slot_off
            )
            if choose_incoming:
                _merge_score_note_fields(incoming, prev, prefer_incoming=False)
                dedup[key] = incoming
            else:
                _merge_score_note_fields(prev, incoming, prefer_incoming=False)
                if best_p_off is not None and best_p_off > prev.slot_off:
                    prev.pedal_slot_off = best_p_off
        else:
            dedup[key] = ScoreNote(
                on,
                off,
                midi,
                staff="RH",
                velocity=vel,
                source="detected",
                pedal_slot_off=pedal_slot_off,
                **extra,
            )

    # Every member of a folded chord receives the same onset and offset.
    _unify_rolled_offsets(list(dedup.values()))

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
        grp.sort(key=lambda x: (x.exact_start_ql, x.exact_end_ql, x.slot_on, x.slot_off))
        for i, nt in enumerate(grp):
            if i + 1 < len(grp):
                nxt = grp[i + 1]
                nxt_on = nxt.slot_on
                if (
                    nt.tuplet_ratio == (3, 2)
                    and nt.tuplet_beat_slot is not None
                    and nt.tuplet_sub_on is not None
                    and nt.tuplet_sub_dur is not None
                ):
                    if nt.exact_end_ql > nxt.exact_start_ql:
                        beat_ql = Fraction(nt.tuplet_beat_slot, SLOTS_PER_BEAT)
                        delta_sub = (nxt.exact_start_ql - beat_ql) * 3 - nt.tuplet_sub_on
                        if delta_sub.denominator == 1 and delta_sub >= 1:
                            nt.tuplet_sub_dur = int(delta_sub)
                            nt.slot_off = max(
                                nt.slot_on + 1,
                                min(
                                    nt.slot_off,
                                    nt.tuplet_beat_slot
                                    + round((nt.tuplet_sub_on + nt.tuplet_sub_dur) * 4.0 / 3.0),
                                ),
                            )
                        else:
                            nt.tuplet_beat_slot = None
                            nt.tuplet_sub_on = None
                            nt.tuplet_sub_dur = None
                            nt.tuplet_ratio = None
                            nt.slot_off = min(nt.slot_off, nxt_on)
                        truncated_cnt += 1
                    elif nt.slot_off > nxt_on and nxt.tuplet_beat_slot != nt.tuplet_beat_slot:
                        nt.slot_off = nxt_on
                elif nt.slot_off > nxt_on:
                    nt.slot_off = nxt_on
                    truncated_cnt += 1
                if nt.pedal_slot_off is not None:
                    nt.pedal_slot_off = min(nt.pedal_slot_off, nxt_on)
                    if nt.pedal_slot_off <= nt.slot_off:
                        nt.pedal_slot_off = None
            if nt.exact_end_ql > nt.exact_start_ql and nt.slot_off > nt.slot_on:
                cleaned.append(nt)

    # Truncation must not discard the expressive metadata carried by a note.
    _unify_rolled_offsets(cleaned)
    cleaned = [nt for nt in cleaned if nt.slot_off > nt.slot_on]

    cleaned.sort(key=lambda x: (x.slot_on, x.midi))
    rolled_ids = {
        nt.rolled_group_id for nt in cleaned if nt.rolled_group_id is not None
    }
    triplet_beats = {
        nt.tuplet_beat_slot for nt in cleaned if nt.tuplet_beat_slot is not None
    }
    stats = {
        "input_notes": len(raw_notes),
        "output_notes": len(cleaned),
        "deduped": deduped_cnt,
        "dropped_polyphony": dropped_poly,
        "truncated_same_pitch": truncated_cnt,
        "rolled_chords": len(rolled_ids),
        "rolled_notes": sum(1 for nt in cleaned if nt.arpeggiate),
        "triplet_beats": len(triplet_beats),
        "triplet_notes": sum(
            1 for nt in cleaned if nt.tuplet_beat_slot is not None
        ),
    }
    return cleaned, stats
