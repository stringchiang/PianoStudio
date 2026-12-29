"""Structure-aware & slash-bass-aware piano accompaniment engine (Track B)."""
from __future__ import annotations

import math
from dataclasses import dataclass

from pianosheet.chords import spell_midi_in_key
from pianosheet.common import (
    ChordEvent,
    MeasureInfo,
    ParsedChord,
    ScoreNote,
    SongBlueprint,
)

RH_LOW_MIN = 55   # G3
RH_LOW_MAX = 72   # C5
RH_HIGH_MAX = 79  # G5
RH_MAX_SPAN = 12
RH_MAX_NOTES = 5

LH_MIN_MIDI = 33  # A1 (for octave bass lower note)
LH_BASS_MIN = 36  # C2
LH_BASS_MAX = 52  # E3
LH_MAX_SPAN = 12
LH_MAX_NOTES = 2

JUMP_THRESHOLD = 7
LEAP_PENALTY = 2


@dataclass(frozen=True)
class ChordSlice:
    measure_index: int
    slot_on: int
    slot_off: int
    chord: ParsedChord
    structure: str


def _build_chord_slices(bp: SongBlueprint) -> list[ChordSlice]:
    """Slice active chords into per-measure contiguous segments."""
    by_m: dict[int, list[ChordEvent]] = {}
    for ce in bp.chords:
        by_m.setdefault(ce.measure_index, []).append(ce)

    slices: list[ChordSlice] = []
    active_chord: ParsedChord | None = None
    for m in bp.measures:
        events = sorted(by_m.get(m.index, []), key=lambda c: c.slot)
        cur = m.active_slot_start
        for ev in events:
            ev_slot = max(m.active_slot_start, min(m.active_slot_end, ev.slot))
            if ev_slot > cur and active_chord is not None and not active_chord.is_rest:
                slices.append(ChordSlice(m.index, cur, ev_slot, active_chord, m.structure))
            active_chord = ev.chord
            cur = max(cur, ev_slot)
        if cur < m.active_slot_end and active_chord is not None and not active_chord.is_rest:
            slices.append(ChordSlice(m.index, cur, m.active_slot_end, active_chord, m.structure))
    return slices


def _rh_candidates(chord: ParsedChord) -> list[tuple[int, ...]]:
    """Generate playable 3-note (or 4-note for 7ths/9ths) RH voicings in [55, 79]."""
    root_pc = chord.root_pc
    # Use core chord tones: up to 4 tones (root, 3rd/sus, 5th, 7th)
    core_intervals = chord.intervals[:4]
    pcs: list[int] = []
    for iv in core_intervals:
        pc = (root_pc + iv) % 12
        if pc not in pcs:
            pcs.append(pc)
    if not pcs:
        return []

    cands: set[tuple[int, ...]] = set()

    def rec(i: int, acc: list[int]) -> None:
        if i == len(pcs):
            lo, hi = min(acc), max(acc)
            if RH_LOW_MIN <= lo <= RH_LOW_MAX and hi <= RH_HIGH_MAX and hi - lo <= RH_MAX_SPAN:
                cands.add(tuple(sorted(acc)))
            return
        pc = pcs[i]
        for oct_base in (48, 60, 72):
            p = oct_base + pc
            if RH_LOW_MIN <= p <= RH_HIGH_MAX:
                acc.append(p)
                rec(i + 1, acc)
                acc.pop()

    rec(0, [])
    if not cands:
        # Fallback triad centered near C4
        fallback = tuple(sorted(60 + ((root_pc + iv) % 12) for iv in core_intervals[:3]))
        return [fallback]
    return sorted(cands)


def _transition_cost(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    cost = 0
    for x, y in zip(a, b):
        d = abs(x - y)
        cost += d
        if d > JUMP_THRESHOLD:
            cost += LEAP_PENALTY
    return cost


def _dp_voicings(cand_lists: list[list[tuple[int, ...]]]) -> list[tuple[int, ...]]:
    if not cand_lists:
        return []
    # Slight preference for middle register around G4 (67) on the first chord
    best = [abs(sum(c) / len(c) - 67.0) for c in cand_lists[0]]
    backs: list[list[int]] = [[-1] * len(cand_lists[0])]
    for k in range(1, len(cand_lists)):
        prev, cur = cand_lists[k - 1], cand_lists[k]
        new_best = [math.inf] * len(cur)
        new_back = [-1] * len(cur)
        for j, cb in enumerate(cur):
            for i, ca in enumerate(prev):
                c = best[i] + _transition_cost(ca, cb)
                if c < new_best[j]:
                    new_best[j] = c
                    new_back[j] = i
        best = new_best
        backs.append(new_back)
    j_best = min(range(len(best)), key=lambda j: (best[j], cand_lists[-1][j]))
    out: list[tuple[int, ...]] = [()] * len(cand_lists)
    j = j_best
    for k in range(len(cand_lists) - 1, -1, -1):
        out[k] = cand_lists[k][j]
        j = backs[k][j] if k > 0 else -1
    return out


def _choose_bass_midi(bass_pc: int, prev_bass: int | None) -> int:
    """Pick playable LH bass pitch in [36, 52] minimizing leap from prev_bass."""
    cands = [o + (bass_pc % 12) for o in (24, 36, 48) if LH_BASS_MIN <= o + (bass_pc % 12) <= LH_BASS_MAX]
    if not cands:
        return 36 + (bass_pc % 12)
    if prev_bass is None:
        return min(cands, key=lambda p: abs(p - 45))  # Prefer near A2
    return min(cands, key=lambda p: (abs(p - prev_bass), p))


def _clamp_rh_above_lh(rh_midi: int, lh_max: int) -> int:
    p = rh_midi
    while p <= lh_max and p + 12 <= 88:
        p += 12
    return p


def _emit_arpeggio(
    slot_on: int,
    slot_off: int,
    voicing: tuple[int, ...],
    step_slots: int,
    vel: int,
    out: list[ScoreNote],
) -> None:
    if not voicing:
        return
    # Gentle ascending-descending pattern: 0, 1, 2, 1, ...
    if len(voicing) >= 3:
        pat = (voicing[0], voicing[1], voicing[2], voicing[1])
    elif len(voicing) == 2:
        pat = (voicing[0], voicing[1])
    else:
        pat = voicing
    pos = slot_on
    idx = 0
    while pos < slot_off:
        end = min(slot_off, pos + step_slots)
        if end > pos:
            out.append(ScoreNote(pos, end, pat[idx % len(pat)], staff="RH", velocity=vel, source="inferred", reason="arp_texture"))
        pos = end
        idx += 1


def _emit_chord(
    slot_on: int,
    slot_off: int,
    pitches: tuple[int, ...],
    staff: str,
    vel: int,
    reason: str,
    out: list[ScoreNote],
) -> None:
    if slot_off <= slot_on:
        return
    for p in pitches:
        out.append(ScoreNote(slot_on, slot_off, p, staff=staff, velocity=vel, source="inferred", reason=reason))


def _lh_voicing_for_chorus(bass: int, rh_min: int) -> tuple[int, ...]:
    """Octave bass if playable and >= A1, else root+fifth (strictly <= 12 semitones span)."""
    if bass - 12 >= LH_MIN_MIDI and bass < rh_min:
        return (bass - 12, bass)
    if bass + 7 < rh_min:
        return (bass, bass + 7)
    return (bass,)


def arrange_accompaniment(bp: SongBlueprint) -> list[ScoreNote]:
    """Generate structure-aware, slash-bass-aware RH + LH ScoreNotes for Track B."""
    slices = _build_chord_slices(bp)
    if not slices:
        return []

    cand_lists = [_rh_candidates(sl.chord) for sl in slices]
    voicings = _dp_voicings(cand_lists)

    # Index ins_notes by measure for intro/interlude rendering
    ins_by_m: dict[int, list[ScoreNote]] = {}
    for nt in bp.ins_notes:
        for m in bp.measures:
            if m.slot_start <= nt.slot_on < m.slot_end:
                ins_by_m.setdefault(m.index, []).append(nt)
                break

    out: list[ScoreNote] = []
    prev_bass: int | None = None
    rendered_ins_measures: set[int] = set()

    for sl, voicing in zip(slices, voicings):
        dur = sl.slot_off - sl.slot_on
        if dur <= 0:
            continue
        sec = sl.structure.strip().lower()
        bass = _choose_bass_midi(sl.chord.bass_pc, prev_bass)
        prev_bass = bass
        safe_voicing = tuple(sorted(_clamp_rh_above_lh(p, bass) for p in voicing))
        rh_min = min(safe_voicing)

        # ---- INTRO / INTERLUDE ----
        if sec in {"intro", "interlude"}:
            _emit_chord(sl.slot_on, sl.slot_off, (bass,), "LH", 68, "intro_bass", out)
            m_ins = ins_by_m.get(sl.measure_index, [])
            if m_ins:
                if sl.measure_index not in rendered_ins_measures:
                    rendered_ins_measures.add(sl.measure_index)
                    for nt in m_ins:
                        p = _clamp_rh_above_lh(nt.midi, bass)
                        out.append(
                            ScoreNote(
                                max(sl.slot_on if nt.slot_on < sl.slot_on else nt.slot_on, 0),
                                nt.slot_off,
                                p,
                                staff="RH",
                                velocity=78,
                                source="detected",
                                reason="intro_ins_melody",
                            )
                        )
            else:
                _emit_arpeggio(sl.slot_on, sl.slot_off, safe_voicing, 2, 66, out)

        # ---- VERSE (gentle pop broken pattern, not dull quarter hammering) ----
        elif sec == "verse":
            _emit_chord(sl.slot_on, sl.slot_off, (bass,), "LH", 70, "verse_bass", out)
            if dur >= 12:
                # 4/4-length bar: broken 8th pulse on first half, soft chord swell on second half
                mid = sl.slot_on + 8
                _emit_arpeggio(sl.slot_on, mid, safe_voicing, 2, 66, out)
                _emit_chord(mid, sl.slot_off, safe_voicing, "RH", 64, "verse_pad", out)
            else:
                _emit_arpeggio(sl.slot_on, sl.slot_off, safe_voicing, 2, 66, out)

        # ---- PRE-CHORUS / BRIDGE (building continuous 8th-note momentum) ----
        elif sec in {"pre-chorus", "bridge"}:
            if dur >= 12:
                half = sl.slot_on + 8
                _emit_chord(sl.slot_on, half, (bass,), "LH", 76, "build_bass", out)
                _emit_chord(half, sl.slot_off, (bass,), "LH", 74, "build_bass", out)
            else:
                _emit_chord(sl.slot_on, sl.slot_off, (bass,), "LH", 74, "build_bass", out)
            _emit_arpeggio(sl.slot_on, sl.slot_off, safe_voicing, 2, 74, out)

        # ---- CHORUS (full rhythmic pop comping + octave LH bass) ----
        elif sec == "chorus":
            lh_ch = _lh_voicing_for_chorus(bass, rh_min)
            if dur >= 12:
                # Syncopated pop rhythm: dotted quarter (6) + eighth (2) + half (8)
                p1 = sl.slot_on + 6
                p2 = sl.slot_on + 8
                _emit_chord(sl.slot_on, p2, lh_ch, "LH", 84, "chorus_bass", out)
                _emit_chord(p2, sl.slot_off, lh_ch, "LH", 82, "chorus_bass", out)
                _emit_chord(sl.slot_on, p1, safe_voicing, "RH", 84, "chorus_comp", out)
                _emit_chord(p1, p2, safe_voicing, "RH", 76, "chorus_comp", out)
                _emit_chord(p2, sl.slot_off, safe_voicing, "RH", 82, "chorus_comp", out)
            elif dur >= 8:
                # 2/4-length bar: quarter (4) + two eighths (2 + 2)
                p1 = sl.slot_on + 4
                p2 = sl.slot_on + 6
                _emit_chord(sl.slot_on, sl.slot_off, lh_ch, "LH", 84, "chorus_bass", out)
                _emit_chord(sl.slot_on, p1, safe_voicing, "RH", 84, "chorus_comp", out)
                _emit_chord(p1, p2, safe_voicing, "RH", 78, "chorus_comp", out)
                _emit_chord(p2, sl.slot_off, safe_voicing, "RH", 76, "chorus_comp", out)
            else:
                _emit_chord(sl.slot_on, sl.slot_off, lh_ch, "LH", 82, "chorus_bass", out)
                _emit_chord(sl.slot_on, sl.slot_off, safe_voicing, "RH", 80, "chorus_comp", out)

        # ---- OUTRO (tapering sustained chord) ----
        elif sec == "outro":
            _emit_chord(sl.slot_on, sl.slot_off, (bass,), "LH", 62, "outro_bass", out)
            _emit_chord(sl.slot_on, sl.slot_off, safe_voicing, "RH", 62, "outro_pad", out)

        # ---- DEFAULT (gentle pop ballad comping) ----
        else:
            _emit_chord(sl.slot_on, sl.slot_off, (bass,), "LH", 70, "default_bass", out)
            _emit_arpeggio(sl.slot_on, sl.slot_off, safe_voicing, 2, 68, out)

    # Deduplicate any overlapping notes on the same pitch+staff+onset
    dedup: dict[tuple[str, int, int], ScoreNote] = {}
    for nt in out:
        key = (nt.staff, nt.slot_on, nt.midi)
        if key not in dedup or nt.slot_off > dedup[key].slot_off:
            nt.spelling = spell_midi_in_key(nt.midi, bp.key_tonic, bp.key_mode)
            dedup[key] = nt
    result = sorted(dedup.values(), key=lambda n: (n.slot_on, n.staff, n.midi))
    return _enforce_non_overlap_per_pitch(result)


def _enforce_non_overlap_per_pitch(notes: list[ScoreNote]) -> list[ScoreNote]:
    """Ensure identical pitch on the same staff does not overlap across consecutive events."""
    by_key: dict[tuple[str, int], list[ScoreNote]] = {}
    for nt in notes:
        by_key.setdefault((nt.staff, nt.midi), []).append(nt)
    cleaned: list[ScoreNote] = []
    for _k, group in by_key.items():
        group.sort(key=lambda n: (n.slot_on, n.slot_off))
        for i, nt in enumerate(group):
            if i + 1 < len(group) and nt.slot_off > group[i + 1].slot_on:
                nt.slot_off = group[i + 1].slot_on
            if nt.slot_off > nt.slot_on:
                cleaned.append(nt)
    cleaned.sort(key=lambda n: (n.slot_on, n.staff, n.midi))
    return cleaned


def check_playability(
    notes: list[ScoreNote],
    max_lh_notes: int = LH_MAX_NOTES,
    max_rh_notes: int = RH_MAX_NOTES,
    max_rh_span: int = RH_MAX_SPAN,
    max_lh_span: int = LH_MAX_SPAN,
) -> list[dict]:
    """Independent playability violation checker for RH/LH ScoreNotes."""
    violations: list[dict] = []
    by_staff: dict[str, list[ScoreNote]] = {"RH": [], "LH": []}
    for n in notes:
        s_ql = n.exact_start_ql
        e_ql = n.exact_end_ql
        if e_ql <= s_ql:
            violations.append({"kind": "non_positive_dur", "slot": n.slot_on, "detail": f"{n.staff} midi={n.midi}"})
        if not (21 <= n.midi <= 108):
            violations.append({"kind": "midi_out_of_range", "slot": n.slot_on, "detail": f"{n.staff} midi={n.midi}"})
        if n.staff in by_staff and e_ql > s_ql:
            by_staff[n.staff].append(n)

    # Check simultaneous sounding notes using exact Fraction QL intervals
    for staff in ("LH", "RH"):
        staff_notes = by_staff[staff]
        if not staff_notes:
            continue
        limit = max_rh_notes if staff == "RH" else max_lh_notes
        span_lim = max_rh_span if staff == "RH" else max_lh_span
        onsets = sorted({(n.exact_start_ql, n.slot_on) for n in staff_notes})
        seen_ql: set = set()
        for t_ql, rep_slot in onsets:
            if t_ql in seen_ql:
                continue
            seen_ql.add(t_ql)
            midis = [n.midi for n in staff_notes if n.exact_start_ql <= t_ql < n.exact_end_ql]
            if not midis:
                continue
            if len(midis) > limit:
                violations.append({"kind": f"{staff.lower()}_count", "slot": rep_slot, "detail": f"{len(midis)} > {limit}"})
            if max(midis) - min(midis) > span_lim:
                violations.append({"kind": f"{staff.lower()}_span", "slot": rep_slot, "detail": f"span {max(midis) - min(midis)} > {span_lim}"})

    # Hand-crossing check on overlapping exact Fraction QL intervals (grouped per RH voice+onset)
    rh_notes = [n for n in notes if n.staff == "RH"]
    lh_notes = [n for n in notes if n.staff == "LH"]
    rh_by_key: dict[tuple, tuple[int, object, int]] = {}
    for n in rh_notes:
        k = (n.exact_start_ql, n.voice)
        if k in rh_by_key:
            lo, end, rep = rh_by_key[k]
            rh_by_key[k] = (min(lo, n.midi), max(end, n.exact_end_ql), rep)
        else:
            rh_by_key[k] = (n.midi, n.exact_end_ql, n.slot_on)
    rh_spans = sorted((k[0], v[0], v[1], v[2]) for k, v in rh_by_key.items())
    for ln in lh_notes:
        l_on = ln.exact_start_ql
        l_off = ln.exact_end_ql
        for r_on, r_min, r_off, r_slot in rh_spans:
            if r_on < l_off and l_on < r_off and r_min <= ln.midi:
                violations.append(
                    {
                        "kind": "cross_hands",
                        "slot": ln.slot_on,
                        "detail": f"LH {ln.midi} >= min(RH) {r_min} (RH slot {r_slot})",
                    }
                )
                break
    return violations
