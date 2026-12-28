"""Shared clean MusicXML & MIDI engraving engine (used by Track B and future Track A)."""
from __future__ import annotations

import copy
from collections import Counter
from dataclasses import dataclass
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
    voice: int = 1
    fingering: int | None = None
    staff: str = "RH"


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
        sp = nt.spelling if nt.spelling is not None else spell_midi_in_key(nt.midi, tonic, mode)
        spans: list[tuple[int, int, int]] = []
        for m in measures:
            a = max(nt.slot_on, m.slot_start)
            b = min(nt.slot_off, m.slot_end)
            if b > a:
                spans.append((m.index, a, b))
        if not spans:
            continue
        n_spans = len(spans)
        for i, (m_idx, a, b) in enumerate(spans):
            if n_spans == 1:
                t_type = None
            elif i == 0:
                t_type = "start"
            elif i == n_spans - 1:
                t_type = "stop"
            else:
                t_type = "continue"
            # Attach fingering only on initial onset fragment (not tied continuations)
            frag_fing = nt.fingering if t_type in (None, "start") else None
            by_measure.setdefault(m_idx, []).append(
                NoteFragment(
                    m_idx, a, b, nt.midi, nt.velocity, sp, t_type,
                    voice=nt.voice, fingering=frag_fing, staff=nt.staff,
                )
            )
    return by_measure


def _make_m21_element(frags: list[NoteFragment], ql: float):
    from music21 import articulations, note, tie  # type: ignore
    from music21.chord import Chord  # type: ignore

    if len(frags) == 1:
        f = frags[0]
        el = note.Note(pitch=make_pitch(f.midi, f.spelling), quarterLength=ql)
        el.volume.velocity = max(1, min(127, f.velocity))
        if f.tie_type is not None:
            el.tie = tie.Tie(f.tie_type)
        if f.fingering is not None:
            fing = articulations.Fingering(str(f.fingering))
            fing.placement = "above" if f.staff == "RH" else "below"
            el.articulations.append(fing)
        return el

    # Deduplicate same MIDI pitch inside a chord
    uniq: dict[int, NoteFragment] = {}
    for f in sorted(frags, key=lambda x: x.midi):
        uniq[f.midi] = f
    ordered = [uniq[m] for m in sorted(uniq)]
    if len(ordered) == 1:
        return _make_m21_element(ordered, ql)

    ch = Chord([make_pitch(f.midi, f.spelling) for f in ordered], quarterLength=ql)
    ch.volume.velocity = max(1, min(127, int(round(sum(f.velocity for f in ordered) / len(ordered)))))
    # Attach uniform chord tie when all notes share tie_type; else per-note fallback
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
    return ch


def _emit_single_voice(target, v_frags: list[NoteFragment], m: MeasureInfo) -> None:
    """Emit one non-overlapping voice's notes/chords and explicit rests into target."""
    from music21 import note  # type: ignore

    by_span: dict[tuple[int, int], list[NoteFragment]] = {}
    for f in v_frags:
        by_span.setdefault((f.slot_on, f.slot_off), []).append(f)
    groups = sorted(by_span.items(), key=lambda kv: (kv[0][0], kv[0][1]))

    cur = m.slot_start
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
            target.insert(
                (cur - m.slot_start) / SLOTS_PER_BEAT,
                note.Rest(quarterLength=(s_on - cur) / SLOTS_PER_BEAT),
            )
        ql = (s_off - s_on) / SLOTS_PER_BEAT
        target.insert((s_on - m.slot_start) / SLOTS_PER_BEAT, _make_m21_element(f_list, ql))
        cur = s_off
    if cur < m.slot_end:
        target.insert(
            (cur - m.slot_start) / SLOTS_PER_BEAT,
            note.Rest(quarterLength=(m.slot_end - cur) / SLOTS_PER_BEAT),
        )


def _fill_measure_notes(measure, frags: list[NoteFragment], m: MeasureInfo) -> None:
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


def _select_leadsheet_notes(bp: SongBlueprint, include_intro_ins: bool) -> list[ScoreNote]:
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
                    cue_notes.append(nt)
                break
    return sorted(list(bp.vocal_notes) + cue_notes, key=lambda n: (n.slot_on, n.midi))


def build_leadsheet_score(bp: SongBlueprint, include_intro_ins: bool = True):
    """Build a clean single-staff treble Lead Sheet with slash chords, sections, and ties."""
    from music21 import clef, expressions, meter, stream, tempo  # type: ignore

    logical = _select_leadsheet_notes(bp, include_intro_ins=include_intro_ins)
    frags_by_m = _split_notes_across_measures(logical, bp.measures, bp.key_tonic, bp.key_mode)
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
        for ce in sorted(chords_by_m.get(m.index, []), key=lambda c: c.slot):
            if ce.chord.is_rest:
                continue
            off = max(0.0, min((m.total_slots - 1) / SLOTS_PER_BEAT, (ce.slot - m.slot_start) / SLOTS_PER_BEAT))
            mm.insert(off, make_chord_symbol(ce.respec_root, ce.chord.music21_kind, ce.respec_bass))
        part.append(mm)

    part.makeAccidentals(inPlace=True)
    score.insert(0, part)
    return score, logical


def build_piano_vocal_score(bp: SongBlueprint, accomp_notes: list[ScoreNote]):
    """Build a 3-staff Piano-Vocal score (Vocal + Piano Grand Staff RH/LH)."""
    from music21 import clef, expressions, instrument, layout, meter, stream, tempo  # type: ignore

    rh_notes = [n for n in accomp_notes if n.staff == "RH"]
    lh_notes = [n for n in accomp_notes if n.staff == "LH"]
    voc_frags = _split_notes_across_measures(bp.vocal_notes, bp.measures, bp.key_tonic, bp.key_mode)
    rh_frags = _split_notes_across_measures(rh_notes, bp.measures, bp.key_tonic, bp.key_mode)
    lh_frags = _split_notes_across_measures(lh_notes, bp.measures, bp.key_tonic, bp.key_mode)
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
            for target, cl in ((mv, clef.TrebleClef()), (mr, clef.TrebleClef()), (ml, clef.BassClef())):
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

        for ce in sorted(chords_by_m.get(m.index, []), key=lambda c: c.slot):
            if ce.chord.is_rest:
                continue
            off = max(0.0, min((m.total_slots - 1) / SLOTS_PER_BEAT, (ce.slot - m.slot_start) / SLOTS_PER_BEAT))
            mv.insert(off, make_chord_symbol(ce.respec_root, ce.chord.music21_kind, ce.respec_bass))

        p_voc.append(mv)
        s_rh.append(mr)
        s_lh.append(ml)

    for p in (p_voc, s_rh, s_lh):
        p.makeAccidentals(inPlace=True)

    sg = layout.StaffGroup([s_rh, s_lh], name="Piano", abbreviation="Pno.", symbol="brace")
    score.append(p_voc)
    score.append(s_rh)
    score.append(s_lh)
    score.insert(0, sg)
    return score, list(bp.vocal_notes) + list(rh_notes) + list(lh_notes)


def build_piano_solo_score(bp: SongBlueprint, piano_notes: list[ScoreNote]):
    """Build a clean 2-staff Grand Staff piano score (RH Treble + LH Bass) for Track A."""
    from music21 import clef, expressions, instrument, layout, meter, stream, tempo  # type: ignore

    rh_notes = [n for n in piano_notes if n.staff == "RH"]
    lh_notes = [n for n in piano_notes if n.staff == "LH"]
    rh_frags = _split_notes_across_measures(rh_notes, bp.measures, bp.key_tonic, bp.key_mode)
    lh_frags = _split_notes_across_measures(lh_notes, bp.measures, bp.key_tonic, bp.key_mode)
    chords_by_m = _index_chords(bp.chords)
    sections_by_m = _index_sections(bp.sections)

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

        _fill_measure_notes(mr, rh_frags.get(m.index, []), m)
        _fill_measure_notes(ml, lh_frags.get(m.index, []), m)

        for ce in sorted(chords_by_m.get(m.index, []), key=lambda c: c.slot):
            if ce.chord.is_rest:
                continue
            off = max(0.0, min((m.total_slots - 1) / SLOTS_PER_BEAT, (ce.slot - m.slot_start) / SLOTS_PER_BEAT))
            mr.insert(off, make_chord_symbol(ce.respec_root, ce.chord.music21_kind, ce.respec_bass))

        s_rh.append(mr)
        s_lh.append(ml)

    for p in (s_rh, s_lh):
        p.makeAccidentals(inPlace=True)

    sg = layout.StaffGroup([s_rh, s_lh], name="Piano", abbreviation="Pno.", symbol="brace")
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


def _extract_merged_part_notes(
    score,
) -> tuple[list[tuple[int, str, list[tuple[float, float, int, int]]]], int]:
    """Chronologically merge tied notes per part (el.tie.type before sub.tie.type).

    Avoids music21 10.5.2 stripTies() bugs where intra-measure 1.25-ql chord
    splits or multi-voice barline ties leave inconsistent per-note tie flags or
    re-articulated MIDI notes.
    """
    from music21 import harmony, stream  # type: ignore

    tie_ord = {"stop": 0, "continue": 1, None: 2, "start": 3}
    part_tracks: list[tuple[int, str, list[tuple[float, float, int, int]]]] = []
    unclosed_ties = 0

    for part_idx, part in enumerate(score.parts):
        open_ties: dict[int, tuple[float, float, int]] = {}
        merged: list[tuple[float, float, int, int]] = []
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
                    vel = max(1, min(127, int(vel_raw) if vel_raw is not None else 80))
                    el_tt = el.tie.type if getattr(el, "tie", None) is not None else None
                    items = list(el.notes) if getattr(el, "isChord", False) else [el]
                    for sub in items:
                        midi = int(sub.pitch.midi)
                        # CRITICAL: check element-level tie before sub-note tie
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
                        merged.append((s0, q0, midi, v0))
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
                        merged.append((abs_start, ql, midi, vel))
                    else:
                        s0, q0, v0 = open_ties.pop(midi)
                        merged.append((s0, q0 + ql, midi, v0))
                else:
                    merged.append((abs_start, ql, midi, vel))

            bar_ql = float(m.highestTime)
            if bar_ql <= 0.0 and getattr(m, "barDuration", None) is not None:
                bar_ql = float(m.barDuration.quarterLength)
            bar_start_ql += bar_ql

        if open_ties:
            unclosed_ties += len(open_ties)
            for midi, (s0, q0, v0) in open_ties.items():
                merged.append((s0, q0, midi, v0))

        part_tracks.append((part_idx, part.partName or f"Part {part_idx + 1}", merged))

    return part_tracks, unclosed_ties


def export_musicxml_and_midi(score, xml_path: Path, mid_path: Path) -> None:
    """Export MusicXML (with harmony) and clean tie-merged MIDI (harmony stripped)."""
    import pretty_midi
    from music21 import meter, stream, tempo  # type: ignore

    xml_path.parent.mkdir(parents=True, exist_ok=True)
    mid_path.parent.mkdir(parents=True, exist_ok=True)
    score.write("musicxml", fp=str(xml_path))

    # Extract all tempo marks along the score timeline for piecewise-linear ql -> sec mapping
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

    # Build piecewise-linear segments: (seg_start_ql, seg_start_sec, bpm)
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

    # Copy time signature changes from first part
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


def verify_roundtrip(
    xml_path: Path,
    mid_path: Path,
    logical_notes: list[ScoreNote],
    bpm: float,
) -> dict:
    """Verify MusicXML (chronological per-part tie merge) and MIDI round-trip."""
    import pretty_midi
    from music21 import converter  # type: ignore

    want_xml: Counter[tuple[int, float]] = Counter(
        (n.midi, round(n.quarter_length, 4)) for n in logical_notes
    )
    want_pcs = {n.midi % 12 for n in logical_notes}
    sec_per_slot = 60.0 / max(30.0, round(bpm)) / SLOTS_PER_BEAT
    want_dur_s = sum(n.dur_slots * sec_per_slot for n in logical_notes)

    parsed = converter.parse(str(xml_path))
    part_tracks, unclosed_ties = _extract_merged_part_notes(parsed)
    got_xml: Counter[tuple[int, float]] = Counter(
        (midi, round(dur_ql, 4))
        for _pi, _name, nlist in part_tracks
        for _s, dur_ql, midi, _v in nlist
    )
    xml_pcs = {m % 12 for m, _q in got_xml}
    xml_ok = (got_xml == want_xml) and (xml_pcs == want_pcs) and (unclosed_ties == 0)
    xml_diff = "" if xml_ok else f"unclosed={unclosed_ties} diff={list((want_xml - got_xml).items())[:5]}"

    # MIDI round-trip (count, pitch classes, total duration)
    pm = pretty_midi.PrettyMIDI(str(mid_path))
    midi_notes = [nt for inst in pm.instruments for nt in inst.notes]
    got_pcs = {int(nt.pitch) % 12 for nt in midi_notes}
    got_dur_s = float(sum(float(nt.end) - float(nt.start) for nt in midi_notes))
    n_want = len(logical_notes)
    n_got = len(midi_notes)
    dur_tol = max(0.05, 0.002 * want_dur_s)
    dur_ok = abs(got_dur_s - want_dur_s) <= dur_tol
    midi_ok = (n_got == n_want) and (got_pcs == want_pcs) and dur_ok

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
            "dur_want_s": round(want_dur_s, 3),
            "dur_got_s": round(got_dur_s, 3),
            "dur_ok": bool(dur_ok),
        },
    }
