"""Shared clean MusicXML & MIDI engraving engine (used by Track B and future Track A)."""
from __future__ import annotations

import copy
from collections import Counter
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path

from pianosheet.chords import make_chord_symbol, make_pitch, spell_midi_in_key
from pianosheet.common import (
    SLOTS_PER_BEAT,
    ChordEvent,
    MeasureInfo,
    ScoreNote,
    SectionMarker,
    SongBlueprint,
)


@dataclass(frozen=True)
class NoteFragment:
    measure_index: int
    slot_on: int
    slot_off: int
    midi: int
    velocity: int
    spelling: tuple[str, int, int] | None
    tie_type: str | None  # None | "start" | "continue" | "stop"
    start_ql: Fraction
    end_ql: Fraction
    voice: int = 1
    fingering: int | None = None
    staff: str = "RH"
    arpeggiate: bool = False
    arpeggiate_dir: str | None = None
    rolled_group_id: int | None = None
    tuplet_beat_slot: int | None = None
    tuplet_sub_on: int | None = None
    tuplet_sub_dur: int | None = None
    tuplet_ratio: tuple[int, int] | None = None


def _set_exact_duration(el, ql: Fraction | float) -> None:
    """Use music21's exact Duration for tuplets and other nonstandard denominators."""
    from music21 import duration  # type: ignore

    if (
        isinstance(ql, Fraction)
        and ql.denominator not in (1, 2, 4, 8, 16)
    ):
        el.duration = duration.Duration(ql)
    else:
        el.quarterLength = float(ql)


def _exact_offset(delta: Fraction) -> float | Fraction:
    denominator = delta.denominator
    if denominator > 0 and denominator & (denominator - 1) == 0:
        return float(delta)
    return delta


def _split_notes_across_measures(
    notes: list[ScoreNote],
    measures: list[MeasureInfo],
    tonic: str,
    mode: str,
) -> dict[int, list[NoteFragment]]:
    """Split logical notes across measure boundaries with proper tie_type tags."""
    by_measure: dict[int, list[NoteFragment]] = {}
    if not measures:
        return by_measure

    for nt in notes:
        if nt.slot_off <= nt.slot_on:
            continue
        sp = nt.spelling if nt.spelling is not None else spell_midi_in_key(
            nt.midi, tonic, mode
        )
        note_start = nt.exact_start_ql
        note_end = nt.exact_end_ql
        spans: list[tuple[int, int, int, Fraction, Fraction]] = []
        for m in measures:
            measure_start = Fraction(m.slot_start, SLOTS_PER_BEAT)
            measure_end = Fraction(m.slot_end, SLOTS_PER_BEAT)
            start_ql = max(note_start, measure_start)
            end_ql = min(note_end, measure_end)
            if end_ql > start_ql:
                slot_on = max(nt.slot_on, m.slot_start)
                slot_off = min(nt.slot_off, m.slot_end)
                spans.append((m.index, slot_on, slot_off, start_ql, end_ql))

        if not spans:
            continue
        n_spans = len(spans)
        crosses_barline = n_spans > 1
        for i, (m_idx, a, b, start_ql, end_ql) in enumerate(spans):
            if n_spans == 1:
                t_type = None
            elif i == 0:
                t_type = "start"
            elif i == n_spans - 1:
                t_type = "stop"
            else:
                t_type = "continue"
            initial = t_type in (None, "start")
            by_measure.setdefault(m_idx, []).append(
                NoteFragment(
                    measure_index=m_idx,
                    slot_on=a,
                    slot_off=b,
                    midi=nt.midi,
                    velocity=nt.velocity,
                    spelling=sp,
                    tie_type=t_type,
                    start_ql=start_ql,
                    end_ql=end_ql,
                    voice=nt.voice,
                    fingering=nt.fingering if initial else None,
                    staff=nt.staff,
                    arpeggiate=nt.arpeggiate if initial else False,
                    arpeggiate_dir=nt.arpeggiate_dir if initial else None,
                    rolled_group_id=nt.rolled_group_id,
                    tuplet_beat_slot=nt.tuplet_beat_slot,
                    tuplet_sub_on=nt.tuplet_sub_on,
                    tuplet_sub_dur=nt.tuplet_sub_dur,
                    tuplet_ratio=None if crosses_barline else nt.tuplet_ratio,
                )
            )
    return by_measure


def _make_m21_element(frags: list[NoteFragment], ql: Fraction | float):
    from music21 import articulations, expressions, note, tie  # type: ignore
    from music21.chord import Chord  # type: ignore

    if len(frags) == 1:
        f = frags[0]
        el = note.Note(pitch=make_pitch(f.midi, f.spelling))
        _set_exact_duration(el, ql)
        el.volume.velocity = max(1, min(127, f.velocity))
        if f.tie_type is not None:
            el.tie = tie.Tie(f.tie_type)
        if f.fingering is not None:
            fing = articulations.Fingering(str(f.fingering))
            fing.placement = "above" if f.staff == "RH" else "below"
            el.articulations.append(fing)
        return el

    # Deduplicate same MIDI pitch inside a chord.
    uniq: dict[int, NoteFragment] = {}
    for f in sorted(frags, key=lambda x: x.midi):
        uniq[f.midi] = f
    ordered = [uniq[m] for m in sorted(uniq)]
    if len(ordered) == 1:
        return _make_m21_element(ordered, ql)

    ch = Chord([make_pitch(f.midi, f.spelling) for f in ordered])
    _set_exact_duration(ch, ql)
    ch.volume.velocity = max(
        1, min(127, int(round(sum(f.velocity for f in ordered) / len(ordered))))
    )
    # Attach uniform chord tie when all notes share tie_type; else per-note fallback.
    tie_types = {f.tie_type for f in ordered}
    if len(tie_types) == 1:
        only_tie = next(iter(tie_types))
        if only_tie is not None:
            ch.tie = tie.Tie(only_tie)
    elif any(t is not None for t in tie_types):
        for n_el, f in zip(ch.notes, ordered):
            if f.tie_type is not None:
                n_el.tie = tie.Tie(f.tie_type)
    if any(f.fingering is not None for f in ordered):
        placement = "above" if ordered[0].staff == "RH" else "below"
        for f in ordered:
            if f.fingering is not None:
                fing = articulations.Fingering(str(f.fingering))
                fing.placement = placement
                ch.articulations.append(fing)

    arpeggiated = [f for f in ordered if f.arpeggiate]
    if len(ordered) >= 2 and arpeggiated:
        requested_dir = next(
            (f.arpeggiate_dir for f in arpeggiated if f.arpeggiate_dir), None
        )
        arp_dir = requested_dir if requested_dir in ("normal", "down") else "normal"
        ch.expressions.append(expressions.ArpeggioMark(arp_dir))
    return ch


def _emit_single_voice(
    target, v_frags: list[NoteFragment], m: MeasureInfo
) -> None:
    """Emit one non-overlapping voice's notes/chords and explicit rests exactly."""
    from music21 import note  # type: ignore

    by_span: dict[tuple[Fraction, Fraction], list[NoteFragment]] = {}
    for f in v_frags:
        by_span.setdefault((f.start_ql, f.end_ql), []).append(f)
    groups = sorted(by_span.items(), key=lambda kv: (kv[0][0], kv[0][1]))

    m_start_ql = Fraction(m.slot_start, SLOTS_PER_BEAT)
    m_end_ql = Fraction(m.slot_end, SLOTS_PER_BEAT)
    cur = m_start_ql
    for i, ((s_on, s_off), f_list) in enumerate(groups):
        if s_on < cur:
            s_on = cur
        if i + 1 < len(groups):
            next_on = groups[i + 1][0][0]
            if s_off > next_on:
                s_off = next_on
        if s_off <= s_on:
            continue
        if s_on > cur:
            gap = s_on - cur
            rest = note.Rest()
            _set_exact_duration(rest, gap)
            target.insert(_exact_offset(cur - m_start_ql), rest)
        ql = s_off - s_on
        target.insert(
            _exact_offset(s_on - m_start_ql),
            _make_m21_element(f_list, ql),
        )
        cur = s_off
    if cur < m_end_ql:
        gap = m_end_ql - cur
        rest = note.Rest()
        _set_exact_duration(rest, gap)
        target.insert(_exact_offset(cur - m_start_ql), rest)


def _fill_measure_notes(
    measure, frags: list[NoteFragment], m: MeasureInfo
) -> None:
    """Populate a music21 Measure honoring explicit voice IDs (single or 2-voice)."""
    from music21 import note, stream  # type: ignore

    if not frags:
        measure.insert(0.0, note.Rest(quarterLength=m.total_slots / SLOTS_PER_BEAT))
        return

    vids = sorted({f.voice for f in frags})
    if vids == [1]:
        _emit_single_voice(measure, frags, m)
    else:
        for vid in vids:
            v = stream.Voice(id=str(vid))
            _emit_single_voice(v, [f for f in frags if f.voice == vid], m)
            measure.insert(0.0, v)


def _add_metadata(score, title: str) -> None:
    from music21 import metadata  # type: ignore

    md = metadata.Metadata()
    md.title = title
    md.composer = "PianoSheet"
    score.insert(0, md)


def _build_key_obj(tonic: str, mode: str):
    from music21 import key  # type: ignore

    try:
        return key.Key(tonic, mode)
    except Exception:
        return key.Key(tonic.lower(), mode)


def _index_chords(chords: list[ChordEvent]) -> dict[int, list[ChordEvent]]:
    out: dict[int, list[ChordEvent]] = {}
    for ce in chords:
        out.setdefault(ce.measure_index, []).append(ce)
    return out


def _index_sections(sections: list[SectionMarker]) -> dict[int, str]:
    return {s.measure_index: s.label for s in sections}


def _select_leadsheet_notes(
    bp: SongBlueprint, include_intro_ins: bool
) -> list[ScoreNote]:
    if not include_intro_ins or not bp.ins_notes:
        return list(bp.vocal_notes)
    vocal_bars: set[int] = set()
    for nt in bp.vocal_notes:
        for m in bp.measures:
            if m.slot_start <= nt.slot_on < m.slot_end:
                vocal_bars.add(m.index)
                break
    cue_notes: list[ScoreNote] = []
    for nt in bp.ins_notes:
        for m in bp.measures:
            if m.slot_start <= nt.slot_on < m.slot_end:
                sec = m.structure.strip().lower()
                if sec in {"intro", "interlude"} and m.index not in vocal_bars:
                    cue_notes.append(replace(nt, staff="Vocal"))
                break
    return sorted(
        list(bp.vocal_notes) + cue_notes, key=lambda n: (n.slot_on, n.midi)
    )


def build_leadsheet_score(bp: SongBlueprint, include_intro_ins: bool = True):
    """Build a clean single-staff treble Lead Sheet with slash chords, sections, and ties."""
    from music21 import clef, expressions, meter, stream, tempo  # type: ignore

    logical = _select_leadsheet_notes(bp, include_intro_ins=include_intro_ins)
    frags_by_m = _split_notes_across_measures(
        logical, bp.measures, bp.key_tonic, bp.key_mode
    )
    chords_by_m = _index_chords(bp.chords)
    sections_by_m = _index_sections(bp.sections)

    score = stream.Score()
    _add_metadata(score, bp.title)
    part = stream.Part(partName="Melody")
    part.partAbbreviation = "Mel."

    prev_ts: str | None = None
    for k, m in enumerate(bp.measures):
        mm = stream.Measure(number=k + 1)
        ts_str = f"{m.meter_num}/{m.meter_den}"
        if k == 0:
            mm.insert(0.0, clef.TrebleClef())
            mm.insert(0.0, _build_key_obj(bp.key_tonic, bp.key_mode))
            mm.insert(0.0, tempo.MetronomeMark(number=max(30, round(bp.bpm))))
        if ts_str != prev_ts:
            mm.insert(0.0, meter.TimeSignature(ts_str))
            prev_ts = ts_str
        if m.index in sections_by_m:
            mm.insert(0.0, expressions.RehearsalMark(sections_by_m[m.index]))
        _fill_measure_notes(mm, frags_by_m.get(m.index, []), m)
        for ce in sorted(
            chords_by_m.get(m.index, []), key=lambda c: c.slot
        ):
            if ce.chord.is_rest:
                continue
            off = max(
                0.0,
                min(
                    (m.total_slots - 1) / SLOTS_PER_BEAT,
                    (ce.slot - m.slot_start) / SLOTS_PER_BEAT,
                ),
            )
            mm.insert(
                off,
                make_chord_symbol(
                    ce.respec_root, ce.chord.music21_kind, ce.respec_bass
                ),
            )
        part.append(mm)

    part.makeAccidentals(inPlace=True)
    score.insert(0, part)
    return score, logical


def build_piano_vocal_score(bp: SongBlueprint, accomp_notes: list[ScoreNote]):
    """Build a 3-staff Piano-Vocal score (Vocal + Piano Grand Staff RH/LH)."""
    from music21 import (
        clef,
        expressions,
        instrument,
        layout,
        meter,
        stream,
        tempo,
    )  # type: ignore

    rh_notes = [n for n in accomp_notes if n.staff == "RH"]
    lh_notes = [n for n in accomp_notes if n.staff == "LH"]
    voc_frags = _split_notes_across_measures(
        bp.vocal_notes, bp.measures, bp.key_tonic, bp.key_mode
    )
    rh_frags = _split_notes_across_measures(
        rh_notes, bp.measures, bp.key_tonic, bp.key_mode
    )
    lh_frags = _split_notes_across_measures(
        lh_notes, bp.measures, bp.key_tonic, bp.key_mode
    )
    chords_by_m = _index_chords(bp.chords)
    sections_by_m = _index_sections(bp.sections)

    score = stream.Score()
    _add_metadata(score, bp.title)

    p_voc = stream.Part(partName="Vocal")
    p_voc.partAbbreviation = "Voc."
    p_voc.insert(0, instrument.Vocalist())

    s_rh = stream.PartStaff(partName="Piano")
    s_rh.partAbbreviation = "Pno."
    s_rh.insert(0, instrument.Piano())

    s_lh = stream.PartStaff(partName="Piano")
    s_lh.partAbbreviation = "Pno."
    s_lh.insert(0, instrument.Piano())

    prev_ts: str | None = None
    for k, m in enumerate(bp.measures):
        mv = stream.Measure(number=k + 1)
        mr = stream.Measure(number=k + 1)
        ml = stream.Measure(number=k + 1)
        ts_str = f"{m.meter_num}/{m.meter_den}"
        if k == 0:
            for target, cl in (
                (mv, clef.TrebleClef()),
                (mr, clef.TrebleClef()),
                (ml, clef.BassClef()),
            ):
                target.insert(0.0, cl)
                target.insert(0.0, _build_key_obj(bp.key_tonic, bp.key_mode))
            mv.insert(0.0, tempo.MetronomeMark(number=max(30, round(bp.bpm))))
        if ts_str != prev_ts:
            for target in (mv, mr, ml):
                target.insert(0.0, meter.TimeSignature(ts_str))
            prev_ts = ts_str
        if m.index in sections_by_m:
            mv.insert(0.0, expressions.RehearsalMark(sections_by_m[m.index]))

        _fill_measure_notes(mv, voc_frags.get(m.index, []), m)
        _fill_measure_notes(mr, rh_frags.get(m.index, []), m)
        _fill_measure_notes(ml, lh_frags.get(m.index, []), m)

        for ce in sorted(
            chords_by_m.get(m.index, []), key=lambda c: c.slot
        ):
            if ce.chord.is_rest:
                continue
            off = max(
                0.0,
                min(
                    (m.total_slots - 1) / SLOTS_PER_BEAT,
                    (ce.slot - m.slot_start) / SLOTS_PER_BEAT,
                ),
            )
            mv.insert(
                off,
                make_chord_symbol(
                    ce.respec_root, ce.chord.music21_kind, ce.respec_bass
                ),
            )

        p_voc.append(mv)
        s_rh.append(mr)
        s_lh.append(ml)

    for p in (p_voc, s_rh, s_lh):
        p.makeAccidentals(inPlace=True)

    sg = layout.StaffGroup(
        [s_rh, s_lh], name="Piano", abbreviation="Pno.", symbol="brace"
    )
    score.append(p_voc)
    score.append(s_rh)
    score.append(s_lh)
    score.insert(0, sg)
    return score, list(bp.vocal_notes) + list(rh_notes) + list(lh_notes)


def _section_dynamic(label: str) -> str | None:
    text = label.lower()
    if any(word in text for word in ("intro", "outro", "verse", "soft", "quiet")):
        return "mp"
    if any(word in text for word in ("pre-chorus", "prechorus", "bridge", "interlude")):
        return "mf"
    if any(word in text for word in ("chorus", "climax", "solo", "drop")):
        return "f"
    return None


def build_piano_solo_score(
    bp: SongBlueprint,
    piano_notes: list[ScoreNote],
    emit_section_dynamics: bool = False,
    velocity_dynamics: list[tuple[int, str]] | None = None,
):
    """Build a clean 2-staff Grand Staff piano score (RH Treble + LH Bass)."""
    from music21 import (
        clef,
        dynamics,
        expressions,
        instrument,
        layout,
        meter,
        stream,
        tempo,
    )  # type: ignore

    rh_notes = [n for n in piano_notes if n.staff == "RH"]
    lh_notes = [n for n in piano_notes if n.staff == "LH"]
    rh_frags = _split_notes_across_measures(
        rh_notes, bp.measures, bp.key_tonic, bp.key_mode
    )
    lh_frags = _split_notes_across_measures(
        lh_notes, bp.measures, bp.key_tonic, bp.key_mode
    )
    chords_by_m = _index_chords(bp.chords)
    sections_by_m = _index_sections(bp.sections)

    dynamics_by_measure: dict[int, list[str]] = {}
    previous_mark: str | None = None
    if emit_section_dynamics and bp.sections:
        for section in bp.sections:
            mark = _section_dynamic(section.label)
            if mark is None or mark == previous_mark:
                continue
            dynamics_by_measure.setdefault(section.measure_index, []).append(mark)
            previous_mark = mark
    elif velocity_dynamics is not None:
        for measure_index, mark in velocity_dynamics:
            if mark == previous_mark:
                continue
            dynamics_by_measure.setdefault(measure_index, []).append(mark)
            previous_mark = mark

    score = stream.Score()
    _add_metadata(score, bp.title)

    s_rh = stream.PartStaff(partName="Piano")
    s_rh.partAbbreviation = "Pno."
    s_rh.insert(0, instrument.Piano())

    s_lh = stream.PartStaff(partName="Piano")
    s_lh.partAbbreviation = "Pno."
    s_lh.insert(0, instrument.Piano())

    prev_ts: str | None = None
    for k, m in enumerate(bp.measures):
        mr = stream.Measure(number=k + 1)
        ml = stream.Measure(number=k + 1)
        ts_str = f"{m.meter_num}/{m.meter_den}"
        if k == 0:
            for target, cl in ((mr, clef.TrebleClef()), (ml, clef.BassClef())):
                target.insert(0.0, cl)
                target.insert(0.0, _build_key_obj(bp.key_tonic, bp.key_mode))
            mr.insert(0.0, tempo.MetronomeMark(number=max(30, round(bp.bpm))))
        if ts_str != prev_ts:
            for target in (mr, ml):
                target.insert(0.0, meter.TimeSignature(ts_str))
            prev_ts = ts_str
        if m.index in sections_by_m:
            mr.insert(0.0, expressions.RehearsalMark(sections_by_m[m.index]))
        for mark in dynamics_by_measure.get(m.index, []):
            mr.insert(0.0, dynamics.Dynamic(mark))

        _fill_measure_notes(mr, rh_frags.get(m.index, []), m)
        _fill_measure_notes(ml, lh_frags.get(m.index, []), m)

        for ce in sorted(
            chords_by_m.get(m.index, []), key=lambda c: c.slot
        ):
            if ce.chord.is_rest:
                continue
            off = max(
                0.0,
                min(
                    (m.total_slots - 1) / SLOTS_PER_BEAT,
                    (ce.slot - m.slot_start) / SLOTS_PER_BEAT,
                ),
            )
            mr.insert(
                off,
                make_chord_symbol(
                    ce.respec_root, ce.chord.music21_kind, ce.respec_bass
                ),
            )

        s_rh.append(mr)
        s_lh.append(ml)

    for p in (s_rh, s_lh):
        p.makeAccidentals(inPlace=True)

    sg = layout.StaffGroup(
        [s_rh, s_lh], name="Piano", abbreviation="Pno.", symbol="brace"
    )
    score.append(s_rh)
    score.append(s_lh)
    score.insert(0, sg)
    return score, list(rh_notes) + list(lh_notes)


def strip_harmony_elements(score) -> None:
    """Remove all Harmony/ChordSymbol elements in-place (prevents music21 MIDI leakage)."""
    from music21 import harmony  # type: ignore

    for cs in list(score.recurse().getElementsByClass(harmony.Harmony)):
        site = cs.activeSite
        if site is not None:
            site.remove(cs)


def build_synced_playback_score(
    score,
    measures: list[MeasureInfo],
    strip_vocal: bool = False,
):
    """Deep-copy score, strip Harmony, and lock per-measure tempo to real song timing."""
    from music21 import tempo  # type: ignore

    pb = copy.deepcopy(score)
    strip_harmony_elements(pb)
    if strip_vocal and len(pb.parts) >= 3:
        voc_part = pb.parts[0]
        pb.remove(voc_part)
    if not pb.parts:
        return pb

    top_part = pb.parts[0]
    part_measures = list(top_part.getElementsByClass("Measure"))
    for m_el, m_info in zip(part_measures, measures):
        for old_mm in list(m_el.getElementsByClass(tempo.MetronomeMark)):
            m_el.remove(old_mm)
        m_el.insert(0.0, tempo.MetronomeMark(number=m_info.local_bpm))
    return pb


def _part_staff_tag(part, part_idx: int) -> str:
    """Infer RH/LH/Vocal from parsed MusicXML part and staff identities."""
    name = (part.partName or "").lower()
    if "vocal" in name or "melody" in name:
        return "Vocal"
    abbr = (getattr(part, "partAbbreviation", "") or "").lower()
    if "vocal" in abbr or "melody" in abbr or "voc" in abbr or abbr.startswith("mel"):
        return "Vocal"

    # PartStaff objects retain their staff number in id after a MusicXML parse.
    identity = " ".join(
        str(value or "")
        for value in (
            getattr(part, "id", None),
            getattr(part, "partName", None),
            getattr(part, "partAbbreviation", None),
        )
    ).lower()
    staff_number = 0
    digits = "".join(ch for ch in identity if ch.isdigit())
    if digits:
        # Grand-staff ids commonly end in Staff1/Staff2; for plain Part ids use
        # the final digit only when the id explicitly mentions a staff.
        if "staff" in identity:
            staff_number = int(digits[-1])
        elif "p1-" in identity or "part1" in identity:
            staff_number = 1

    has_bass = any(
        clef_obj.__class__.__name__ in {"BassClef", "Fclef"}
        for clef_obj in part.recurse().getElementsByClass("Clef")
    )
    if staff_number == 2 or (staff_number == 0 and has_bass and "piano" in name):
        return "LH"
    if staff_number == 1:
        return "RH"
    if has_bass and not any(
        clef_obj.__class__.__name__ in {"TrebleClef", "Gclef"}
        for clef_obj in part.recurse().getElementsByClass("Clef")
    ):
        return "LH"
    if part_idx == 1 and len(part.score.parts) >= 2:
        return "LH"
    return "RH"


def _merge_part_notes(
    part, part_idx: int, staff_tag: str | None = None
):
    """Chronologically merge tied notes, optionally retaining an exact staff tag."""
    from music21 import harmony, stream  # type: ignore

    tie_ord = {"stop": 0, "continue": 1, None: 2, "start": 3}
    open_ties: dict[int, tuple[float, float, int]] = {}
    merged: list[tuple[float, float, int, int] | tuple[float, float, int, int, str]] = []
    unclosed_ties = 0
    bar_start_ql = 0.0

    for m in part.getElementsByClass(stream.Measure):
        voices = list(m.getElementsByClass(stream.Voice))
        containers = voices if voices else [m]
        events: list[tuple[float, int, int, float, str | None, int]] = []
        for cont in containers:
            for el in cont.notes:
                if isinstance(el, harmony.Harmony):
                    continue
                ql = float(el.quarterLength)
                off = float(el.offset)
                vel_raw = el.volume.velocity if el.volume is not None else None
                vel = max(
                    1, min(127, int(vel_raw) if vel_raw is not None else 80)
                )
                el_tt = (
                    el.tie.type if getattr(el, "tie", None) is not None else None
                )
                items = list(el.notes) if getattr(el, "isChord", False) else [el]
                for sub in items:
                    midi = int(sub.pitch.midi)
                    # Check element-level tie before sub-note tie.
                    tt = (
                        el_tt
                        if el_tt is not None
                        else (sub.tie.type if sub.tie is not None else None)
                    )
                    events.append((off, tie_ord.get(tt, 2), midi, ql, tt, vel))
        events.sort(key=lambda x: (x[0], x[1], x[2]))

        for off, _ord, midi, ql, tt, vel in events:
            abs_start = bar_start_ql + off
            if tt == "start":
                if midi in open_ties:
                    unclosed_ties += 1
                    s0, q0, v0 = open_ties.pop(midi)
                    if staff_tag is None:
                        merged.append((s0, q0, midi, v0))
                    else:
                        merged.append((s0, q0, midi, v0, staff_tag))
                open_ties[midi] = (abs_start, ql, vel)
            elif tt == "continue":
                if midi not in open_ties:
                    unclosed_ties += 1
                    open_ties[midi] = (abs_start, ql, vel)
                else:
                    s0, q0, v0 = open_ties[midi]
                    open_ties[midi] = (s0, q0 + ql, v0)
            elif tt == "stop":
                if midi not in open_ties:
                    unclosed_ties += 1
                    if staff_tag is None:
                        merged.append((abs_start, ql, midi, vel))
                    else:
                        merged.append((abs_start, ql, midi, vel, staff_tag))
                else:
                    s0, q0, v0 = open_ties.pop(midi)
                    if staff_tag is None:
                        merged.append((s0, q0 + ql, midi, v0))
                    else:
                        merged.append((s0, q0 + ql, midi, v0, staff_tag))
            else:
                if staff_tag is None:
                    merged.append((abs_start, ql, midi, vel))
                else:
                    merged.append((abs_start, ql, midi, vel, staff_tag))

        bar_ql = float(m.highestTime)
        if bar_ql <= 0.0 and getattr(m, "barDuration", None) is not None:
            bar_ql = float(m.barDuration.quarterLength)
        bar_start_ql += bar_ql

    if open_ties:
        unclosed_ties += len(open_ties)
        for midi, (s0, q0, v0) in open_ties.items():
            if staff_tag is None:
                merged.append((s0, q0, midi, v0))
            else:
                merged.append((s0, q0, midi, v0, staff_tag))
    return merged, unclosed_ties


def _extract_merged_part_notes_with_staff(
    score,
) -> tuple[
    list[tuple[float, float, int, int, str]], int
]:
    """Staff-aware counterpart used by round-trip verification."""
    all_notes: list[tuple[float, float, int, int, str]] = []
    unclosed_ties = 0
    for part_idx, part in enumerate(score.parts):
        staff_tag = _part_staff_tag(part, part_idx)
        notes, unclosed = _merge_part_notes(part, part_idx, staff_tag)
        all_notes.extend(notes)  # type: ignore[arg-type]
        unclosed_ties += unclosed
    return all_notes, unclosed_ties


def _extract_merged_part_notes(
    score,
) -> tuple[
    list[tuple[int, str, list[tuple[float, float, int, int]]]], int
]:
    """Chronologically merge tied notes per part, preserving the legacy API."""
    unclosed_ties = 0
    part_tracks: list[
        tuple[int, str, list[tuple[float, float, int, int]]]
    ] = []
    for part_idx, part in enumerate(score.parts):
        merged, unclosed = _merge_part_notes(part, part_idx)
        unclosed_ties += unclosed
        part_tracks.append(
            (part_idx, part.partName or f"Part {part_idx + 1}", merged)  # type: ignore[arg-type]
        )
    return part_tracks, unclosed_ties


def export_musicxml_and_midi(
    score, xml_path: Path, mid_path: Path
) -> None:
    """Export MusicXML (with harmony) and clean tie-merged MIDI (harmony stripped)."""
    import pretty_midi
    from music21 import meter, stream, tempo  # type: ignore

    xml_path.parent.mkdir(parents=True, exist_ok=True)
    mid_path.parent.mkdir(parents=True, exist_ok=True)
    score.write("musicxml", fp=str(xml_path))

    # Extract all tempo marks along the score timeline for piecewise-linear ql -> sec mapping.
    tempo_events: list[tuple[float, float]] = []
    if score.parts:
        bar_ql_acc = 0.0
        for m in score.parts[0].getElementsByClass(stream.Measure):
            for mm in m.getElementsByClass(tempo.MetronomeMark):
                if mm.number is not None:
                    off_ql = bar_ql_acc + float(mm.offset or 0.0)
                    bpm_val = max(30.0, float(mm.number))
                    if tempo_events and abs(tempo_events[-1][0] - off_ql) < 1e-6:
                        tempo_events[-1] = (off_ql, bpm_val)
                    else:
                        tempo_events.append((off_ql, bpm_val))
            bar_ql = float(m.highestTime)
            if bar_ql <= 0.0 and getattr(m, "barDuration", None) is not None:
                bar_ql = float(m.barDuration.quarterLength)
            bar_ql_acc += bar_ql
    if not tempo_events:
        for mm in score.recurse().getElementsByClass(tempo.MetronomeMark):
            if mm.number is not None:
                tempo_events.append((0.0, max(30.0, float(mm.number))))
                break
    if not tempo_events:
        tempo_events = [(0.0, 120.0)]
    if tempo_events[0][0] > 1e-6:
        tempo_events.insert(0, (0.0, tempo_events[0][1]))

    tempo_segs: list[tuple[float, float, float]] = []
    cur_sec = 0.0
    for idx, (t_ql, t_bpm) in enumerate(tempo_events):
        if idx > 0:
            prev_ql, prev_bpm = tempo_events[idx - 1]
            cur_sec += (t_ql - prev_ql) * (60.0 / prev_bpm)
        tempo_segs.append((t_ql, cur_sec, t_bpm))

    def ql_to_sec(ql: float) -> float:
        seg_ql, seg_sec, seg_bpm = tempo_segs[0]
        for s_ql, s_sec, s_bpm in tempo_segs:
            if ql >= s_ql - 1e-9:
                seg_ql, seg_sec, seg_bpm = s_ql, s_sec, s_bpm
            else:
                break
        return max(0.0, seg_sec + (ql - seg_ql) * (60.0 / seg_bpm))

    initial_bpm = tempo_segs[0][2]
    pm = pretty_midi.PrettyMIDI(initial_tempo=initial_bpm)
    if len(tempo_segs) > 1:
        res = pm.resolution
        pm._tick_scales = [
            (int(round(s_ql * res)), 60.0 / (s_bpm * res))
            for s_ql, _s_sec, s_bpm in tempo_segs
        ]
        if hasattr(pm, "_update_tick_to_time"):
            last_ql = max(s_ql for s_ql, _s_sec, _s_bpm in tempo_segs)
            pm._update_tick_to_time(int(round((last_ql + 16.0) * res)))

    if score.parts:
        bar_start_ql = 0.0
        for m in score.parts[0].getElementsByClass(stream.Measure):
            for ts in m.getElementsByClass(meter.TimeSignature):
                pm.time_signature_changes.append(
                    pretty_midi.TimeSignature(
                        int(ts.numerator), int(ts.denominator), ql_to_sec(bar_start_ql)
                    )
                )
            bar_ql = float(m.highestTime)
            if bar_ql <= 0.0 and getattr(m, "barDuration", None) is not None:
                bar_ql = float(m.barDuration.quarterLength)
            bar_start_ql += bar_ql

    part_tracks, _unclosed = _extract_merged_part_notes(score)
    for _part_idx, name, notes_list in part_tracks:
        if not notes_list:
            continue
        lname = name.lower()
        prog = 52 if ("vocal" in lname or "melody" in lname) else 0
        inst = pretty_midi.Instrument(program=prog, name=name)
        for start_ql, dur_ql, midi, vel in notes_list:
            if dur_ql <= 0.0:
                continue
            inst.notes.append(
                pretty_midi.Note(
                    velocity=vel,
                    pitch=midi,
                    start=ql_to_sec(start_ql),
                    end=ql_to_sec(start_ql + dur_ql),
                )
            )
        pm.instruments.append(inst)

    pm.write(str(mid_path))


def _verification_tempo_segments(parsed, bpm: float) -> list[tuple[float, float]]:
    from music21 import tempo  # type: ignore

    marks = list(parsed.flatten().getElementsByClass(tempo.MetronomeMark))
    segments: list[tuple[float, float]] = []
    for mark in marks:
        if mark.number is None:
            continue
        offset = float(mark.getOffsetInHierarchy(parsed)) if hasattr(
            mark, "getOffsetInHierarchy"
        ) else float(mark.offset or 0.0)
        segments.append((offset, max(30.0, float(mark.number))))
    segments.sort(key=lambda item: item[0])
    if not segments:
        return [(0.0, max(30.0, float(round(bpm))))]
    if segments[0][0] > 0.0:
        segments.insert(0, (0.0, segments[0][1]))
    return segments


def _note_duration_seconds(
    start_ql: float,
    end_ql: float,
    tempo_segments: list[tuple[float, float]],
) -> float:
    total = 0.0
    cursor = start_ql
    for idx, (seg_start, seg_bpm) in enumerate(tempo_segments):
        seg_end = (
            tempo_segments[idx + 1][0]
            if idx + 1 < len(tempo_segments)
            else float("inf")
        )
        # Select the segment containing the cursor, including a note beginning
        # before the first explicit tempo mark.
        if cursor < seg_start and idx + 1 < len(tempo_segments):
            continue
        if cursor >= seg_end:
            continue
        stop = min(end_ql, seg_end)
        if stop > cursor:
            total += (stop - cursor) * 60.0 / seg_bpm
            cursor = stop
        if cursor >= end_ql:
            break
    if cursor < end_ql:
        seg_bpm = tempo_segments[-1][1]
        total += (end_ql - cursor) * 60.0 / seg_bpm
    return total


def _ql_to_seconds(ql: float, tempo_segments: list[tuple[float, float]]) -> float:
    return _note_duration_seconds(0.0, ql, tempo_segments)


def verify_roundtrip(
    xml_path: Path,
    mid_path: Path,
    logical_notes: list[ScoreNote],
    bpm: float,
    measures: list[MeasureInfo] | None = None,
) -> dict:
    """Verify staff-aware MusicXML and tempo-aware MIDI round-trips."""
    import pretty_midi
    from music21 import converter  # type: ignore

    want_xml = Counter(
        (
            n.staff,
            round(float(n.exact_start_ql), 4),
            round(float(n.exact_end_ql - n.exact_start_ql), 4),
            n.midi,
        )
        for n in logical_notes
    )
    want_pcs = {n.midi % 12 for n in logical_notes}

    parsed = converter.parse(str(xml_path))
    staff_notes, unclosed_ties = _extract_merged_part_notes_with_staff(parsed)
    got_xml = Counter(
        (
            staff,
            round(float(s_ql), 4),
            round(float(dur_ql), 4),
            midi,
        )
        for s_ql, dur_ql, midi, _vel, staff in staff_notes
    )
    xml_pcs = {key[3] % 12 for key in got_xml}
    xml_ok = (
        got_xml == want_xml
        and xml_pcs == want_pcs
        and unclosed_ties == 0
    )
    xml_diff = (
        ""
        if xml_ok
        else f"unclosed={unclosed_ties} diff={list((want_xml - got_xml).items())[:5]}"
    )

    tempo_segments = _verification_tempo_segments(parsed, bpm)
    want_dur_s = sum(
        _note_duration_seconds(
            float(n.exact_start_ql), float(n.exact_end_ql), tempo_segments
        )
        for n in logical_notes
    )

    pm = pretty_midi.PrettyMIDI(str(mid_path))
    midi_notes = [nt for inst in pm.instruments for nt in inst.notes]
    got_pcs = {int(nt.pitch) % 12 for nt in midi_notes}
    want_pitches = Counter(n.midi for n in logical_notes)
    got_pitches = Counter(int(nt.pitch) for nt in midi_notes)
    pitch_ok = got_pitches == want_pitches

    want_by_pitch: dict[int, list[tuple[float, float]]] = {}
    for n in logical_notes:
        s_sec = _ql_to_seconds(float(n.exact_start_ql), tempo_segments)
        e_sec = _ql_to_seconds(float(n.exact_end_ql), tempo_segments)
        want_by_pitch.setdefault(int(n.midi), []).append((s_sec, e_sec))
    got_by_pitch: dict[int, list[tuple[float, float]]] = {}
    for nt in midi_notes:
        got_by_pitch.setdefault(int(nt.pitch), []).append((float(nt.start), float(nt.end)))

    timing_ok = pitch_ok
    if timing_ok:
        for pitch_midi, exp_list in want_by_pitch.items():
            exp_list.sort()
            got_list = sorted(got_by_pitch.get(pitch_midi, []))
            for (exp_s, exp_e), (got_s, got_e) in zip(exp_list, got_list):
                if abs(got_s - exp_s) > 0.05 or abs(got_e - exp_e) > 0.05:
                    timing_ok = False
                    break
            if not timing_ok:
                break

    got_dur_s = float(sum(float(nt.end) - float(nt.start) for nt in midi_notes))
    n_want = len(logical_notes)
    n_got = len(midi_notes)
    dur_tol = max(0.05, 0.002 * want_dur_s)
    dur_ok = abs(got_dur_s - want_dur_s) <= dur_tol
    midi_ok = (n_got == n_want) and (got_pcs == want_pcs) and pitch_ok and timing_ok and dur_ok

    return {
        "ok": bool(xml_ok and midi_ok),
        "musicxml": {
            "ok": bool(xml_ok),
            "n_want": sum(want_xml.values()),
            "n_got": sum(got_xml.values()),
            "diff": xml_diff,
        },
        "midi": {
            "ok": bool(midi_ok),
            "n_want": n_want,
            "n_got": n_got,
            "pc_match": got_pcs == want_pcs,
            "pitch_match": bool(pitch_ok),
            "timing_ok": bool(timing_ok),
            "dur_want_s": round(want_dur_s, 3),
            "dur_got_s": round(got_dur_s, 3),
            "dur_ok": bool(dur_ok),
        },
    }
