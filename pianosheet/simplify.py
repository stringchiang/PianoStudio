"""Beginner piano simplification, white-key transposition, and variant generator."""
from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path

from pianosheet.arrange import check_playability
from pianosheet.chords import (
    normalize_mode,
    parse_pitch_name_pc,
    spell_midi_in_key,
    spell_pc_name_in_key,
)
from pianosheet.common import (
    ChordEvent,
    MeasureInfo,
    ScoreNote,
    SongBlueprint,
)

PROFILES: tuple[str, ...] = (
    "original",
    "accomp_novice",
    "accomp_beginner",
    "solo_novice",
    "solo_beginner",
)

PROFILE_LIMITS: dict[str, dict[str, int]] = {
    "original": {"max_rh_notes": 5, "max_rh_span": 12, "max_lh_notes": 5, "max_lh_span": 12},
    "accomp_novice": {"max_rh_notes": 2, "max_rh_span": 7, "max_lh_notes": 1, "max_lh_span": 0},
    "accomp_beginner": {"max_rh_notes": 3, "max_rh_span": 12, "max_lh_notes": 2, "max_lh_span": 7},
    "solo_novice": {"max_rh_notes": 1, "max_rh_span": 0, "max_lh_notes": 1, "max_lh_span": 0},
    "solo_beginner": {"max_rh_notes": 1, "max_rh_span": 0, "max_lh_notes": 2, "max_lh_span": 7},
}

_SOLO_RH_MIN = 60  # C4
_SOLO_RH_MAX = 79  # G5
_SOLO_LH_MIN = 36  # C2
_SOLO_LH_MAX = 52  # E3


def make_variant_key(profile: str, key_mode: str, fingering: bool) -> str:
    return f"{profile}__{key_mode}__{'f1' if fingering else 'f0'}"


def default_fingering_for_profile(profile: str) -> bool:
    return profile != "original"


def compute_white_key_shift(key_tonic: str, key_mode: str) -> tuple[str, str, int]:
    """Return (target_tonic, target_mode, semitone_shift) mapping to C major or A minor."""
    mode_n = normalize_mode(key_mode)
    target_tonic = "A" if mode_n == "minor" else "C"
    target_pc = parse_pitch_name_pc(target_tonic)
    tonic_pc = parse_pitch_name_pc(key_tonic)
    d = (target_pc - tonic_pc) % 12
    shift = d - 12 if d > 6 else d
    return target_tonic, mode_n, shift


def transpose_notes_and_chords(
    notes: list[ScoreNote],
    chords: list[ChordEvent],
    key_tonic: str,
    key_mode: str,
    target_tonic: str,
    target_mode: str,
    shift: int,
) -> tuple[list[ScoreNote], list[ChordEvent]]:
    """Transpose ScoreNotes and ChordEvents cleanly and re-spell in target key."""
    out_notes: list[ScoreNote] = []
    for nt in notes:
        new_midi = max(21, min(108, nt.midi + shift))
        sp = spell_midi_in_key(new_midi, target_tonic, target_mode)
        cp = copy.copy(nt)
        cp.midi = new_midi
        cp.spelling = sp
        cp.fingering = None  # Recompute fingering in final key when enabled
        out_notes.append(cp)

    out_chords: list[ChordEvent] = []
    for ce in chords:
        if ce.chord.is_rest:
            out_chords.append(ce)
            continue
        new_root_pc = (ce.chord.root_pc + shift) % 12
        new_bass_pc = (ce.chord.bass_pc + shift) % 12
        new_root_name = spell_pc_name_in_key(new_root_pc, target_tonic, target_mode)
        new_bass_name = (
            spell_pc_name_in_key(new_bass_pc, target_tonic, target_mode)
            if (ce.respec_bass is not None or new_bass_pc != new_root_pc)
            else None
        )
        new_parsed = replace(
            ce.chord,
            root_name=new_root_name,
            root_pc=new_root_pc,
            bass_name=new_bass_name,
            bass_pc=new_bass_pc,
        )
        out_chords.append(
            ChordEvent(
                slot=ce.slot,
                measure_index=ce.measure_index,
                chord=new_parsed,
                respec_root=new_root_name,
                respec_bass=new_bass_name,
                source=ce.source,
            )
        )
    return out_notes, out_chords


def _snap_onsets_to_grid(notes: list[ScoreNote], step: int, max_slot: int) -> dict[int, list[ScoreNote]]:
    """Snap notes to grid `step` (4=quarter, 2=eighth); drop off-beat fills."""
    by_slot: dict[int, list[ScoreNote]] = {}
    for nt in notes:
        if nt.slot_on % step == 0:
            s_on = nt.slot_on
        else:
            # Allow snapping notes within 1 slot onto nearest grid slot if it's empty
            lo = (nt.slot_on // step) * step
            hi = lo + step
            cand = lo if (nt.slot_on - lo) <= (hi - nt.slot_on) else hi
            if cand >= max_slot or abs(cand - nt.slot_on) > 1:
                continue
            s_on = cand
        if 0 <= s_on < max_slot:
            by_slot.setdefault(s_on, []).append(nt)
    return by_slot


def _select_rh_chord(grp: list[ScoreNote], max_notes: int, max_span: int) -> list[ScoreNote]:
    """Keep top note + closest playable inner tones within (max_notes, max_span)."""
    # Deduplicate by MIDI keeping strongest/longest
    dedup: dict[int, ScoreNote] = {}
    for nt in grp:
        prev = dedup.get(nt.midi)
        if prev is None or (nt.velocity, nt.dur_slots) > (prev.velocity, prev.dur_slots):
            dedup[nt.midi] = nt
    ordered = sorted(dedup.values(), key=lambda n: n.midi)
    if not ordered:
        return []
    top = ordered[-1]
    chosen = [top]
    # Prefer lower tones closest to top within max_span (compact close position)
    for cand in reversed(ordered[:-1]):
        if len(chosen) >= max_notes:
            break
        if top.midi - cand.midi <= max_span:
            chosen.append(cand)
    chosen.sort(key=lambda n: n.midi)
    return chosen


def _select_lh_chord(grp: list[ScoreNote], max_notes: int, max_span: int) -> list[ScoreNote]:
    """Keep lowest bass note (+ optional fifth/inner tone within max_span)."""
    dedup: dict[int, ScoreNote] = {}
    for nt in grp:
        prev = dedup.get(nt.midi)
        if prev is None or (nt.velocity, nt.dur_slots) > (prev.velocity, prev.dur_slots):
            dedup[nt.midi] = nt
    ordered = sorted(dedup.values(), key=lambda n: n.midi)
    if not ordered:
        return []
    low = ordered[0]
    if max_notes <= 1 or max_span <= 0:
        return [low]
    chosen = [low]
    # Prefer fifth (7 semitones) or closest inner tone within max_span
    rest = [n for n in ordered[1:] if n.midi - low.midi <= max_span]
    if rest:
        best = max(rest, key=lambda n: (1 if (n.midi - low.midi) == 7 else 0, n.velocity, -abs((n.midi - low.midi) - 7)))
        chosen.append(best)
    chosen.sort(key=lambda n: n.midi)
    return chosen


def _resolve_cross_hand(notes: list[ScoreNote]) -> list[ScoreNote]:
    """Ensure max(LH) < min(RH) across any overlapping intervals."""
    rh = [n for n in notes if n.staff == "RH"]
    lh = [n for n in notes if n.staff == "LH"]
    for ln in lh:
        while True:
            conflict = next(
                (rn for rn in rh if rn.slot_on < ln.slot_off and ln.slot_on < rn.slot_off and ln.midi >= rn.midi),
                None,
            )
            if conflict is None:
                break
            if ln.midi - 12 >= 21:
                ln.midi -= 12
            else:
                break
    # Drop any residual impossible cross-hand note
    clean_lh = [
        ln for ln in lh
        if not any(rn.slot_on < ln.slot_off and ln.slot_on < rn.slot_off and ln.midi >= rn.midi for rn in rh)
    ]
    out = clean_lh + rh
    out.sort(key=lambda n: (n.slot_on, n.staff, n.midi))
    return out


def simplify_accomp(
    hand_notes: list[ScoreNote],
    measures: list[MeasureInfo],
    key_tonic: str,
    key_mode: str,
    level: str,
) -> list[ScoreNote]:
    """Simplify Track A piano notes into single-voice novice or beginner accompaniment."""
    if not hand_notes or not measures:
        return []
    if level == "novice":
        step, rh_max_n, rh_max_s, lh_max_n, lh_max_s = 4, 2, 7, 1, 0
    elif level == "beginner":
        step, rh_max_n, rh_max_s, lh_max_n, lh_max_s = 2, 3, 12, 2, 7
    else:
        raise ValueError(f"Unsupported accomp level: {level!r}")

    max_slot = measures[-1].slot_end
    out: list[ScoreNote] = []

    for staff, max_n, max_s, selector in (
        ("RH", rh_max_n, rh_max_s, _select_rh_chord),
        ("LH", lh_max_n, lh_max_s, _select_lh_chord),
    ):
        raw_staff = [n for n in hand_notes if n.staff == staff]
        if not raw_staff:
            continue
        # For exact-grid priority: keep on-grid notes when present; snap near-grid only if empty
        on_grid: dict[int, list[ScoreNote]] = {}
        off_grid: list[ScoreNote] = []
        for nt in raw_staff:
            if nt.slot_on % step == 0 and 0 <= nt.slot_on < max_slot:
                on_grid.setdefault(nt.slot_on, []).append(nt)
            else:
                off_grid.append(nt)
        for nt in off_grid:
            if nt.slot_on % step == 0:
                continue
            lo = (nt.slot_on // step) * step
            hi = lo + step
            cand = lo if (nt.slot_on - lo) <= (hi - nt.slot_on) else hi
            if 0 <= cand < max_slot and cand not in on_grid and abs(cand - nt.slot_on) <= 1:
                on_grid.setdefault(cand, []).append(nt)

        onsets = sorted(on_grid)
        for i, s_on in enumerate(onsets):
            picked = selector(on_grid[s_on], max_n, max_s)
            if not picked:
                continue
            next_on = onsets[i + 1] if i + 1 < len(onsets) else max_slot
            # Sustain cleanly to next onset (or barline cap of 1 bar max)
            raw_off = max(n.slot_off for n in picked)
            # Snap raw_off up to step boundary for clean notation
            snapped_off = ((raw_off + step - 1) // step) * step
            target_off = max(s_on + step, min(next_on, max(snapped_off, next_on if next_on - s_on <= 8 else snapped_off)))
            target_off = min(max_slot, target_off)
            if target_off <= s_on:
                target_off = min(max_slot, s_on + step)
            if target_off <= s_on:
                continue
            for nt in picked:
                out.append(
                    ScoreNote(
                        slot_on=s_on,
                        slot_off=target_off,
                        midi=nt.midi,
                        staff=staff,
                        velocity=nt.velocity,
                        source="simplified",
                        spelling=spell_midi_in_key(nt.midi, key_tonic, key_mode),
                        voice=1,
                    )
                )

    out = _resolve_cross_hand(out)
    for nt in out:
        nt.spelling = spell_midi_in_key(nt.midi, key_tonic, key_mode)
        nt.voice = 1
    return out


def _clamp_melody_octave_phrase(notes: list[ScoreNote], lo: int = _SOLO_RH_MIN, hi: int = _SOLO_RH_MAX) -> None:
    """Shift melody notes by octaves to stay comfortably inside [lo..hi]."""
    if not notes:
        return
    # Phrase-level octave shift based on median pitch first
    sorted_m = sorted(n.midi for n in notes)
    med = sorted_m[len(sorted_m) // 2]
    while med > hi - 2:
        for n in notes:
            n.midi -= 12
        med -= 12
    while med < lo + 2:
        for n in notes:
            n.midi += 12
        med += 12
    # Individual outlier guard
    for n in notes:
        while n.midi > hi and n.midi - 12 >= lo:
            n.midi -= 12
        while n.midi < lo and n.midi + 12 <= hi:
            n.midi += 12


def _simplify_melody_monophonic(
    raw_melody: list[ScoreNote],
    max_slot: int,
    level: str,
    tonic: str,
    mode: str,
) -> list[ScoreNote]:
    """Produce strictly monophonic RH melody on 8th-note grid (2 slots)."""
    if not raw_melody:
        return []
    step = 2
    by_slot: dict[int, ScoreNote] = {}
    for nt in sorted(raw_melody, key=lambda n: (n.slot_on, -n.midi)):
        # Snap to nearest 8th-note grid slot
        s_on = int(round(nt.slot_on / step) * step)
        if not (0 <= s_on < max_slot):
            continue
        prev = by_slot.get(s_on)
        if prev is None or (nt.dur_slots, nt.velocity, nt.midi) > (prev.dur_slots, prev.velocity, prev.midi):
            by_slot[s_on] = nt

    onsets = sorted(by_slot)
    out: list[ScoreNote] = []
    for i, s_on in enumerate(onsets):
        nt = by_slot[s_on]
        # Novice absorbs rapid 8th-note neighbor blips slightly longer when possible
        next_on = onsets[i + 1] if i + 1 < len(onsets) else max_slot
        raw_off = max(s_on + step, int(round(nt.slot_off / step) * step))
        target_off = max(s_on + step, min(next_on, raw_off))
        if level == "novice" and (next_on - s_on) <= 4 and (raw_off < next_on):
            target_off = next_on
        target_off = min(max_slot, target_off)
        if target_off <= s_on:
            continue
        out.append(
            ScoreNote(
                slot_on=s_on,
                slot_off=target_off,
                midi=nt.midi,
                staff="RH",
                velocity=max(60, nt.velocity),
                source="simplified",
                spelling=spell_midi_in_key(nt.midi, tonic, mode),
                voice=1,
            )
        )
    _clamp_melody_octave_phrase(out, _SOLO_RH_MIN, _SOLO_RH_MAX)
    for n in out:
        n.spelling = spell_midi_in_key(n.midi, tonic, mode)
    return out


def _place_bass_pc(pc: int, max_pitch: int = _SOLO_LH_MAX) -> int:
    """Place pitch class comfortably in [_SOLO_LH_MIN..max_pitch]."""
    hi = min(_SOLO_LH_MAX, max_pitch)
    cands = [o + (pc % 12) for o in (24, 36, 48) if _SOLO_LH_MIN <= o + (pc % 12) <= hi]
    if cands:
        return cands[0] if cands[0] >= 36 else cands[-1]
    return max(24, min(hi, 36 + (pc % 12)))


def simplify_solo(
    bp: SongBlueprint,
    track_a_notes: list[ScoreNote] | None,
    level: str,
    key_mode: str = "original",
) -> tuple[list[ScoreNote], list[ChordEvent], str, str, int, str]:
    """Build beginner solo score (RH monophonic melody + LH simple bass).

    Returns (notes, chords, key_tonic, key_mode, transpose_semitones, solo_source).
    Transposition runs BEFORE register guards so transposed scores stay comfortable.
    """
    if level not in {"novice", "beginner"}:
        raise ValueError(f"Unsupported solo level: {level!r}")
    if not bp.measures:
        return [], list(bp.chords), bp.key_tonic, bp.key_mode, 0, "track_b_vocal"

    # Choose melody source
    if bp.vocal_notes:
        raw_melody = [copy.copy(n) for n in bp.vocal_notes]
        solo_source = "track_b_vocal"
    elif track_a_notes:
        # Topline extraction: highest RH note per onset
        by_on: dict[int, ScoreNote] = {}
        for nt in track_a_notes:
            if nt.staff == "RH":
                prev = by_on.get(nt.slot_on)
                if prev is None or nt.midi > prev.midi:
                    by_on[nt.slot_on] = copy.copy(nt)
        raw_melody = [by_on[k] for k in sorted(by_on)]
        solo_source = "track_a_topline"
    else:
        raw_melody = []
        solo_source = "track_b_vocal"

    # Transpose BEFORE register clamping
    if key_mode == "c_am":
        target_tonic, target_mode, shift = compute_white_key_shift(bp.key_tonic, bp.key_mode)
    else:
        target_tonic, target_mode, shift = bp.key_tonic, normalize_mode(bp.key_mode), 0

    if shift != 0:
        t_mel, t_chords = transpose_notes_and_chords(
            raw_melody, bp.chords, bp.key_tonic, bp.key_mode, target_tonic, target_mode, shift
        )
    else:
        t_mel = raw_melody
        t_chords = list(bp.chords)

    max_slot = bp.measures[-1].slot_end
    rh_notes = _simplify_melody_monophonic(t_mel, max_slot, level, target_tonic, target_mode)
    min_rh = min((n.midi for n in rh_notes), default=_SOLO_RH_MIN)
    bass_ceiling = min(_SOLO_LH_MAX, min_rh - 3)

    # Build LH accompaniment from chords (preferred) or Track A bass fallback
    lh_notes: list[ScoreNote] = []
    if t_chords:
        from pianosheet.arrange import _build_chord_slices

        tmp_bp = copy.copy(bp)
        tmp_bp.chords = t_chords
        tmp_bp.key_tonic = target_tonic
        tmp_bp.key_mode = target_mode
        slices = _build_chord_slices(tmp_bp)
        for sl in slices:
            dur = sl.slot_off - sl.slot_on
            if dur <= 0:
                continue
            bass_pc = sl.chord.bass_pc if sl.chord.bass_pc >= 0 else sl.chord.root_pc
            root_midi = _place_bass_pc(bass_pc, bass_ceiling)
            fifth_midi = root_midi + 7
            if fifth_midi > min_rh - 1:
                fifth_midi = root_midi
            sec = (sl.structure or "").strip().lower()

            if level == "novice":
                lh_notes.append(
                    ScoreNote(
                        sl.slot_on, sl.slot_off, root_midi, "LH", 68, "simplified",
                        spelling=spell_midi_in_key(root_midi, target_tonic, target_mode), voice=1,
                    )
                )
            else:
                # beginner: section-aware simple LH (<= 2 notes, span <= 7)
                if sec == "chorus" and dur >= 8:
                    # Simple root -> fifth broken pulse (quarter notes)
                    cur = sl.slot_on
                    idx = 0
                    while cur < sl.slot_off:
                        nxt = min(sl.slot_off, cur + 4)
                        p = root_midi if (idx % 2 == 0) else fifth_midi
                        lh_notes.append(
                            ScoreNote(
                                cur, nxt, p, "LH", 76 if idx % 2 == 0 else 70, "simplified",
                                spelling=spell_midi_in_key(p, target_tonic, target_mode), voice=1,
                            )
                        )
                        cur = nxt
                        idx += 1
                elif sec in {"pre-chorus", "prechorus", "bridge"} and dur >= 8:
                    # Quarter-note root / dyad pulse
                    mid = sl.slot_on + (dur // 2)
                    lh_notes.append(
                        ScoreNote(
                            sl.slot_on, mid, root_midi, "LH", 74, "simplified",
                            spelling=spell_midi_in_key(root_midi, target_tonic, target_mode), voice=1,
                        )
                    )
                    if fifth_midi != root_midi:
                        lh_notes.append(
                            ScoreNote(
                                mid, sl.slot_off, fifth_midi, "LH", 70, "simplified",
                                spelling=spell_midi_in_key(fifth_midi, target_tonic, target_mode), voice=1,
                            )
                        )
                    else:
                        lh_notes.append(
                            ScoreNote(
                                mid, sl.slot_off, root_midi, "LH", 70, "simplified",
                                spelling=spell_midi_in_key(root_midi, target_tonic, target_mode), voice=1,
                            )
                        )
                else:
                    # Intro / Verse / Outro: sustained root (+ fifth dyad on longer chords for richness)
                    lh_notes.append(
                        ScoreNote(
                            sl.slot_on, sl.slot_off, root_midi, "LH", 68, "simplified",
                            spelling=spell_midi_in_key(root_midi, target_tonic, target_mode), voice=1,
                        )
                    )
    elif track_a_notes:
        # Pure-piano fallback without ss2 chords: sample lowest LH note per bar (novice) / half-bar (beginner)
        raw_lh = [n for n in track_a_notes if n.staff == "LH"]
        seg_len = 16 if level == "novice" else 8
        for m in bp.measures:
            cur = m.slot_start
            while cur < m.slot_end:
                nxt = min(m.slot_end, cur + seg_len)
                hits = [n for n in raw_lh if cur <= n.slot_on < nxt]
                if hits:
                    lowest = min(hits, key=lambda n: n.midi)
                    p = _place_bass_pc((lowest.midi + shift) % 12, bass_ceiling)
                    lh_notes.append(
                        ScoreNote(
                            cur, nxt, p, "LH", 68, "simplified",
                            spelling=spell_midi_in_key(p, target_tonic, target_mode), voice=1,
                        )
                    )
                cur = nxt

    out = _resolve_cross_hand(lh_notes + rh_notes)
    for n in out:
        n.spelling = spell_midi_in_key(n.midi, target_tonic, target_mode)
        n.voice = 1
    out.sort(key=lambda n: (n.slot_on, n.staff, n.midi))
    return out, t_chords, target_tonic, target_mode, shift, solo_source
