"""XML and MIDI engraving markup helpers for piano scores."""

from __future__ import annotations

import math
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pretty_midi
from music21 import converter

from .common import SLOTS_PER_BEAT, ChordEvent, MeasureInfo, ScoreNote


def normalize_pedal_events(
    pedal_intervals: list[list[float]] | list[tuple[float, float]],
    measures: list[MeasureInfo],
) -> list[dict]:
    """Convert second-based pedal intervals into balanced MusicXML events."""
    if not measures or not pedal_intervals:
        return []

    ordered = sorted(measures, key=lambda m: (m.slot_start, m.start_s))
    first = ordered[0]
    last = ordered[-1]
    maximum_ql = last.slot_end / SLOTS_PER_BEAT

    def time_to_ql(seconds: float) -> float:
        if seconds <= first.start_s:
            ql = first.slot_start / SLOTS_PER_BEAT
        elif seconds >= last.end_s:
            ql = last.slot_end / SLOTS_PER_BEAT
        else:
            ql = last.slot_end / SLOTS_PER_BEAT
            for measure in ordered:
                if seconds > measure.end_s:
                    continue
                duration = measure.end_s - measure.start_s
                if duration <= 0.0:
                    ql = measure.slot_start / SLOTS_PER_BEAT
                else:
                    fraction = (seconds - measure.start_s) / duration
                    fraction = min(1.0, max(0.0, fraction))
                    slot = measure.slot_start + fraction * (
                        measure.slot_end - measure.slot_start
                    )
                    ql = slot / SLOTS_PER_BEAT
                break
        return min(maximum_ql, max(0.0, ql))

    intervals: list[tuple[float, float]] = []
    for interval in pedal_intervals:
        if len(interval) != 2:
            continue
        start_s, end_s = float(interval[0]), float(interval[1])
        if not math.isfinite(start_s) or not math.isfinite(end_s):
            continue
        start_ql = time_to_ql(start_s)
        end_ql = time_to_ql(end_s)
        if end_ql - start_ql >= 0.5:
            intervals.append((start_ql, end_ql))
    intervals.sort()

    # Overlaps are one continuous span.  A very short release/press gap is a
    # re-pedalling change, rather than an audible stop followed by a start.
    spans: list[tuple[float, float, list[float]]] = []
    for start_ql, end_ql in intervals:
        if not spans:
            spans.append((start_ql, end_ql, []))
            continue
        span_start, span_end, changes = spans[-1]
        if start_ql <= span_end:
            spans[-1] = (span_start, max(span_end, end_ql), changes)
        elif start_ql - span_end < 0.25:
            changes.append(start_ql)
            spans[-1] = (span_start, max(span_end, end_ql), changes)
        else:
            spans.append((start_ql, end_ql, []))

    measure_starts = [m.slot_start / SLOTS_PER_BEAT for m in ordered]
    measure_ends = [m.slot_end / SLOTS_PER_BEAT for m in ordered]
    actions: list[tuple[float, int, str]] = []

    for span_start, span_end, internal_changes in spans:
        # Locate the measure containing the initial depression.  At a barline,
        # the following measure is the natural containing measure.
        span_measure = 0
        for idx, measure_end in enumerate(measure_ends):
            if span_start < measure_end or idx == len(ordered) - 1:
                span_measure = idx
                break

        split_points: list[float] = []
        split_measure = span_measure + 2
        existing_anchors = [span_start, span_end] + list(internal_changes)
        while split_measure < len(ordered):
            boundary = measure_starts[split_measure]
            if boundary >= span_end:
                break
            if boundary > span_start and all(abs(boundary - a) >= 0.5 for a in existing_anchors):
                split_points.append(boundary)
                existing_anchors.append(boundary)
            split_measure += 2

        points = sorted({round(p, 10) for p in internal_changes + split_points})
        points = [
            p
            for p in points
            if span_start + 1e-8 < p < span_end - 1e-8
        ]
        actions.append((span_start, 1, "start"))
        actions.extend((point, 2, "change") for point in points)
        actions.append((span_end, 0, "stop"))

    # Priority at coincident times makes a release precede a new depression.
    actions.sort(key=lambda item: (item[0], item[1]))
    converted: list[dict] = []
    active = False
    for ql, _, pedal_type in actions:
        ql = min(maximum_ql, max(0.0, ql))
        if pedal_type == "stop":
            if not active:
                continue
            pedal_type = "stop"
        elif not active:
            pedal_type = "start" if pedal_type == "start" else "start"
        elif pedal_type == "start":
            pedal_type = "change"

        if pedal_type == "stop":
            active = False
        else:
            active = True

        measure_idx = len(ordered) - 1
        for idx, (start_ql, end_ql) in enumerate(
            zip(measure_starts, measure_ends)
        ):
            if start_ql <= ql < end_ql:
                measure_idx = idx
                break
        measure = ordered[measure_idx]
        bar_ql = (measure.slot_end - measure.slot_start) / SLOTS_PER_BEAT
        offset = ql - measure_starts[measure_idx]

        # The final barline has no following measure.  Keep its offset strictly
        # inside the final bar, at the finest representable precision here.
        if ql >= measure_ends[measure_idx] and bar_ql > 0.0:
            offset = max(0.0, bar_ql - 0.0001)
        offset = min(max(0.0, round(offset, 4)), bar_ql)
        if offset >= bar_ql and bar_ql > 0.0:
            offset = max(0.0, bar_ql - 0.0001)
        offset = round(offset, 4)

        converted.append(
            {
                "measure_index": measure_idx,
                "offset_ql": offset,
                "pedal_type": pedal_type,
            }
        )

    if not converted:
        return []
    if converted[0]["pedal_type"] != "start":
        converted.insert(
            0,
            {
                "measure_index": converted[0]["measure_index"],
                "offset_ql": converted[0]["offset_ql"],
                "pedal_type": "start",
            },
        )
    if converted[-1]["pedal_type"] != "stop":
        converted.append(
            {
                "measure_index": converted[-1]["measure_index"],
                "offset_ql": converted[-1]["offset_ql"],
                "pedal_type": "stop",
            },
        )
    return converted


def derive_chord_pedal_events(
    chords: list[ChordEvent],
    measures: list[MeasureInfo],
    notes: list[ScoreNote],
) -> list[dict]:
    """Derive balanced chord-change sustain-pedal events for arranged solo piano."""
    if not measures or not notes:
        return []

    ordered = sorted(measures, key=lambda m: m.slot_start)
    lh_notes = [n for n in notes if n.staff == "LH" and n.slot_off > n.slot_on]
    if not lh_notes:
        return []

    active_bars: set[int] = set()
    for m in ordered:
        if any(n.slot_on < m.slot_end and n.slot_off > m.slot_start for n in lh_notes):
            active_bars.add(m.index)
    if not active_bars:
        return []

    chords_by_bar: dict[int, list[ChordEvent]] = {}
    for ce in sorted(chords, key=lambda c: c.slot):
        chords_by_bar.setdefault(ce.measure_index, []).append(ce)

    events: list[dict] = []
    pedal_down = False
    last_sig: tuple[frozenset[int], int] | None = None
    last_event_ql = -10.0
    bars_since_change = 0

    def _emit(m_idx: int, off_ql: float, p_type: str, abs_ql: float) -> None:
        nonlocal pedal_down, last_event_ql, bars_since_change
        events.append({
            "measure_index": m_idx,
            "offset_ql": round(max(0.0, off_ql), 4),
            "pedal_type": p_type,
        })
        pedal_down = p_type != "stop"
        last_event_ql = abs_ql
        bars_since_change = 0

    for pos, m in enumerate(ordered):
        m_start_ql = m.slot_start / SLOTS_PER_BEAT
        m_end_ql = m.slot_end / SLOTS_PER_BEAT
        bar_ql = max(0.25, m_end_ql - m_start_ql)
        if m.index not in active_bars:
            if pedal_down:
                prev_m = ordered[pos - 1]
                prev_bar_ql = max(0.25, (prev_m.slot_end - prev_m.slot_start) / SLOTS_PER_BEAT)
                _emit(prev_m.index, max(0.0, prev_bar_ql - 0.0001), "stop", prev_m.slot_end / SLOTS_PER_BEAT - 0.0001)
                last_sig = None
            continue

        bar_chords = [c for c in chords_by_bar.get(m.index, []) if not c.chord.is_rest]
        if bar_chords:
            for ce in bar_chords:
                abs_ql = max(m_start_ql, min(m_end_ql - 0.0001, ce.slot / SLOTS_PER_BEAT))
                off_ql = min(max(0.0, abs_ql - m_start_ql), max(0.0, bar_ql - 0.0001))
                pcs = frozenset((ce.chord.root_pc + iv) % 12 for iv in ce.chord.intervals)
                sig = (pcs, ce.chord.bass_pc)
                if not pedal_down:
                    _emit(m.index, off_ql, "start", abs_ql)
                    last_sig = sig
                elif sig != last_sig and abs_ql - last_event_ql >= 0.5:
                    _emit(m.index, off_ql, "change", abs_ql)
                    last_sig = sig
            bars_since_change += 1
            if pedal_down and bars_since_change >= 2 and m_end_ql - last_event_ql >= bar_ql:
                if pos + 1 < len(ordered) and ordered[pos + 1].index in active_bars:
                    _emit(ordered[pos + 1].index, 0.0, "change", m_end_ql)
        else:
            if not pedal_down:
                _emit(m.index, 0.0, "start", m_start_ql)
            else:
                bars_since_change += 1
                if bars_since_change >= 2 and m_start_ql - last_event_ql >= 0.5:
                    _emit(m.index, 0.0, "change", m_start_ql)

    if pedal_down:
        # Close at the end of the last active LH measure
        last_pos = max(i for i, m in enumerate(ordered) if m.index in active_bars)
        last_m = ordered[last_pos]
        last_bar_ql = max(0.25, (last_m.slot_end - last_m.slot_start) / SLOTS_PER_BEAT)
        _emit(last_m.index, max(0.0, last_bar_ql - 0.0001), "stop", last_m.slot_end / SLOTS_PER_BEAT - 0.0001)

    return events


def derive_velocity_dynamics(
    hand_notes: list[ScoreNote], measures: list[MeasureInfo]
) -> list[tuple[int, str]]:
    """Derive sparse dynamic marks from median note velocity in 4-bar windows."""
    if not hand_notes or not measures:
        return []

    velocities = np.asarray([note.velocity for note in hand_notes], dtype=float)
    p10, p90 = np.percentile(velocities, [10, 90])
    if p90 - p10 < 25:
        return []

    result: list[tuple[int, str]] = []
    previous_mark = ""
    for window_start in range(0, len(measures), 4):
        window_end = min(window_start + 4, len(measures))
        first_slot = measures[window_start].slot_start
        last_slot = measures[window_end - 1].slot_end
        window_velocities = [
            note.velocity
            for note in hand_notes
            if first_slot <= note.slot_on < last_slot
        ]
        if not window_velocities:
            continue
        median_velocity = float(np.median(window_velocities))
        if median_velocity < 50:
            mark = "p"
        elif median_velocity < 70:
            mark = "mp"
        elif median_velocity < 90:
            mark = "mf"
        else:
            mark = "f"
        if mark != previous_mark:
            result.append((window_start, mark))
            previous_mark = mark
    return result


def inject_pedal_directions_xml(xml_path: Path, pedal_events: list[dict]) -> int:
    """Insert staff-2 sustain-pedal directions at their musical positions."""
    if not pedal_events:
        return 0
    tree = ET.parse(xml_path)
    root = tree.getroot()
    parts = root.findall(".//part")
    if not parts:
        return 0
    part = next(
        (
            candidate
            for candidate in parts
            if any((node.text or "").strip() == "2" for node in candidate.findall(".//staff"))
        ),
        parts[0],
    )

    events_by_measure: dict[int, list[dict]] = {}
    for event in pedal_events:
        events_by_measure.setdefault(event["measure_index"] + 1, []).append(event)

    divisions = 1
    inserted = 0
    for measure in part.findall("measure"):
        m_num = int(measure.get("number", "0"))
        divisions_node = measure.find(".//divisions")
        if divisions_node is not None and divisions_node.text:
            divisions = int(float(divisions_node.text))
        if m_num not in events_by_measure:
            continue

        cursor = 0
        staff2_notes: list[tuple[int, ET.Element]] = []
        for child in list(measure):
            if child.tag == "note":
                duration_node = child.find("duration")
                duration = (
                    int(float(duration_node.text)) if duration_node is not None else 0
                )
                staff_node = child.find("staff")
                is_staff2 = staff_node is not None and (staff_node.text or "").strip() == "2"
                if is_staff2 and child.find("chord") is None:
                    staff2_notes.append((cursor, child))
                if child.find("chord") is None:
                    cursor += duration
            elif child.tag == "backup":
                duration_node = child.find("duration")
                if duration_node is not None:
                    cursor -= int(float(duration_node.text))
            elif child.tag == "forward":
                duration_node = child.find("duration")
                if duration_node is not None:
                    cursor += int(float(duration_node.text))

        # Later events must be inserted later in the XML, so walk backwards.
        for event in sorted(
            events_by_measure[m_num],
            key=lambda item: item["offset_ql"],
            reverse=True,
        ):
            target_divs = round(event["offset_ql"] * divisions)
            eligible = [(pos, note) for pos, note in staff2_notes if pos >= target_divs]
            reference = min(eligible, key=lambda item: item[0])[1] if eligible else None
            if reference is None and staff2_notes:
                _last_position, last_note = staff2_notes[-1]
                children_now = list(measure)
                insert_index = children_now.index(last_note) + 1
                # Skip trailing <chord/> notes belonging to the same chord
                while insert_index < len(children_now) and children_now[insert_index].tag == "note" and children_now[insert_index].find("chord") is not None:
                    insert_index += 1
            elif reference is not None:
                insert_index = list(measure).index(reference)
            else:
                continue

            direction = ET.Element("direction", {"placement": "below"})
            direction_type = ET.SubElement(direction, "direction-type")
            ped_attrs = {
                "type": event["pedal_type"],
                "line": "yes",
                "sign": "yes" if event["pedal_type"] == "start" else "no",
            }
            ET.SubElement(direction_type, "pedal", ped_attrs)
            ET.SubElement(direction, "staff").text = "2"
            measure.insert(insert_index, direction)
            inserted += 1

    tree.write(xml_path, encoding="utf-8", xml_declaration=True)
    return inserted


def inject_pedal_cc64_midi(
    mid_path: Path, pedal_events: list[dict], measures: list[MeasureInfo]
) -> int:
    """Add sustain-pedal ControlChange messages to a piano MIDI instrument."""
    if not pedal_events or not measures:
        return 0
    pm = pretty_midi.PrettyMIDI(str(mid_path))
    if not pm.instruments:
        pm.write(str(mid_path))
        return 0

    targets = [
        instrument
        for instrument in pm.instruments
        if not instrument.is_drum
        and (
            "piano" in instrument.name.lower()
            or "lh" in instrument.name.lower()
            or "rh" in instrument.name.lower()
        )
    ]
    if not targets:
        non_drum = [instrument for instrument in pm.instruments if not instrument.is_drum]
        targets = non_drum[:1] if non_drum else pm.instruments[:1]

    emitted: list[pretty_midi.ControlChange] = []
    for event in pedal_events:
        idx = event["measure_index"]
        if idx < 0 or idx >= len(measures):
            continue
        measure = measures[idx]
        bar_ql = (measure.slot_end - measure.slot_start) / SLOTS_PER_BEAT
        if bar_ql <= 0.0:
            continue
        bar_start = measure.start_s
        bar_end = measure.end_s
        t = bar_start + (event["offset_ql"] / bar_ql) * (bar_end - bar_start)
        kind = event["pedal_type"]
        if kind == "start":
            emitted.append(pretty_midi.ControlChange(number=64, value=127, time=t))
        elif kind == "change":
            emitted.append(
                pretty_midi.ControlChange(number=64, value=0, time=max(0.0, t - 0.01))
            )
            emitted.append(pretty_midi.ControlChange(number=64, value=127, time=t))
        elif kind == "stop":
            emitted.append(pretty_midi.ControlChange(number=64, value=0, time=t))

    for target in targets:
        target.control_changes.extend(
            pretty_midi.ControlChange(number=cc.number, value=cc.value, time=cc.time)
            for cc in emitted
        )
        target.control_changes.sort(key=lambda cc: (cc.time, cc.number, cc.value))
    pm.write(str(mid_path))
    return len(emitted)


def verify_route_b_xml_integrity(
    xml_path: Path,
    expect_pedal: bool = False,
    expect_dynamics: bool = False,
    expect_tuplet: bool = False,
    expect_arpeggiate: bool = False,
) -> dict:
    """Parse an engraved route-B XML file and check required markup."""
    root = ET.parse(xml_path).getroot()
    n_parts = len(root.findall(".//part"))
    n_pedal = len(root.findall(".//pedal"))
    n_pedal_staff2 = sum(
        1
        for direction in root.findall(".//direction")
        if direction.find(".//pedal") is not None
        and any((staff.text or "").strip() == "2" for staff in direction.findall("staff"))
    )
    n_dynamics = len(root.findall(".//dynamics"))
    n_tuplet = len(root.findall(".//time-modification"))
    n_arpeggiate = len(root.findall(".//arpeggiate"))

    warn_msgs: list[str] = []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        converter.parse(str(xml_path), forceSource=True)
    warn_msgs.extend(str(item.message) for item in caught)

    # music21 10.5.2 emits this known parser warning when re-reading valid MusicXML
    # <pedal type="change"/> directions (MuseScore renders them cleanly).
    known_pedal_warnings = [
        m for m in warn_msgs if "Could not import pedal: Error in getting PedalMark" in m
    ]
    unexpected_warnings = [
        m for m in warn_msgs if "Could not import pedal: Error in getting PedalMark" not in m
    ]

    pedal_ok = not expect_pedal or (n_pedal > 0 and n_pedal == n_pedal_staff2)
    dynamics_ok = not expect_dynamics or n_dynamics > 0
    tuplet_ok = not expect_tuplet or n_tuplet > 0
    arpeggiate_ok = not expect_arpeggiate or n_arpeggiate > 0
    warnings_ok = len(unexpected_warnings) == 0
    ok = pedal_ok and dynamics_ok and tuplet_ok and arpeggiate_ok and warnings_ok

    return {
        "ok": ok,
        "n_parts": n_parts,
        "n_pedal": n_pedal,
        "n_pedal_staff2": n_pedal_staff2,
        "n_dynamics": n_dynamics,
        "n_tuplet": n_tuplet,
        "n_arpeggiate": n_arpeggiate,
        "warnings": unexpected_warnings,
        "known_pedal_warnings": len(known_pedal_warnings),
        "pedal_ok": pedal_ok,
        "dynamics_ok": dynamics_ok,
        "tuplet_ok": tuplet_ok,
        "arpeggiate_ok": arpeggiate_ok,
        "warnings_ok": warnings_ok,
    }
