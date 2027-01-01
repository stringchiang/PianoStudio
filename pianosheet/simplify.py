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

SOLO_ALGO_VERSION: int = 3
ACCOMP_ALGO_VERSION: int = 2

PROFILES: tuple[str, ...] = (
    "original",
    "accomp_novice",
    "accomp_beginner",
    "solo_novice",
    "solo_beginner",
    "solo_standard",
    "solo_concert",
)

PROFILE_LIMITS: dict[str, dict[str, int]] = {
    "original": {"max_rh_notes": 5, "max_rh_span": 12, "max_lh_notes": 5, "max_lh_span": 12},
    "accomp_novice": {"max_rh_notes": 2, "max_rh_span": 7, "max_lh_notes": 1, "max_lh_span": 0},
    "accomp_beginner": {"max_rh_notes": 3, "max_rh_span": 12, "max_lh_notes": 2, "max_lh_span": 7},
    "solo_novice": {"max_rh_notes": 1, "max_rh_span": 0, "max_lh_notes": 1, "max_lh_span": 0},
    "solo_beginner": {"max_rh_notes": 1, "max_rh_span": 0, "max_lh_notes": 2, "max_lh_span": 7},
    "solo_standard": {"max_rh_notes": 3, "max_rh_span": 10, "max_lh_notes": 2, "max_lh_span": 12},
    "solo_concert": {"max_rh_notes": 4, "max_rh_span": 12, "max_lh_notes": 3, "max_lh_span": 12},
}

PROFILE_BROKEN_LH_SPAN: dict[str, int] = {
    "solo_novice": 0,
    "solo_beginner": 7,
    "solo_standard": 16,
    "solo_concert": 16,
}


def is_variant_cache_valid(profile: str, rep_doc: dict | None) -> bool:
    """Return True iff a cached variant report matches the current algorithm version."""
    if not isinstance(rep_doc, dict):
        return False
    if profile.startswith("solo_"):
        return rep_doc.get("algo_version") == SOLO_ALGO_VERSION
    if profile in {"original", "accomp_novice", "accomp_beginner"}:
        return rep_doc.get("algo_version") == ACCOMP_ALGO_VERSION
    return True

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
        # For exact-grid priority: keep on-grid notes first.
        # For step=4 (novice), group off-grid chords by original slot_on and snap whole chord together.
        # For step=2 (beginner), drop odd 16th passing fills instead of promoting them.
        on_grid: dict[int, list[ScoreNote]] = {}
        off_grid_by_on: dict[int, list[ScoreNote]] = {}
        for nt in raw_staff:
            if nt.slot_on % step == 0 and 0 <= nt.slot_on < max_slot:
                on_grid.setdefault(nt.slot_on, []).append(nt)
            elif step == 4:
                off_grid_by_on.setdefault(nt.slot_on, []).append(nt)
        if step == 4:
            for orig_on in sorted(off_grid_by_on):
                lo = (orig_on // step) * step
                hi = lo + step
                cand = lo if (orig_on - lo) <= (hi - orig_on) else hi
                if 0 <= cand < max_slot and cand not in on_grid and abs(cand - orig_on) <= 1:
                    on_grid[cand] = list(off_grid_by_on[orig_on])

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
    *,
    clamp_octave: bool = True,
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
    if clamp_octave:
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
    *,
    piano_wav_path: Path | None = None,
    ta_rms_ratio: float | None = None,
    ta_sep_mode: str | None = None,
) -> tuple[list[ScoreNote], list[ChordEvent], str, str, int, str]:
    """Build beginner solo score (RH monophonic melody + LH simple bass).

    Returns (notes, chords, key_tonic, key_mode, transpose_semitones, solo_source).
    Transposition runs BEFORE register guards so transposed scores stay comfortable.
    """
    notes, chords, out_tonic, out_mode, shift, solo_source, _meta = _simplify_solo_with_meta(
        bp,
        track_a_notes,
        level=level,
        key_mode=key_mode,
        piano_wav_path=piano_wav_path,
        ta_rms_ratio=ta_rms_ratio,
        ta_sep_mode=ta_sep_mode,
    )
    return notes, chords, out_tonic, out_mode, shift, solo_source


def _simplify_solo_with_meta(
    bp: SongBlueprint,
    track_a_notes: list[ScoreNote] | None,
    level: str,
    key_mode: str = "original",
    *,
    piano_wav_path: Path | None = None,
    ta_rms_ratio: float | None = None,
    ta_sep_mode: str | None = None,
) -> tuple[list[ScoreNote], list[ChordEvent], str, str, int, str, dict]:
    from pianosheet.solo_arrange import (
        build_continuous_melody,
        compute_measure_piano_confidence,
    )

    if level not in {"novice", "beginner"}:
        raise ValueError(f"Unsupported solo level: {level!r}")
    if not bp.measures:
        return [], list(bp.chords), bp.key_tonic, bp.key_mode, 0, "track_b_vocal", {}

    if key_mode == "c_am":
        target_tonic, target_mode, shift = compute_white_key_shift(bp.key_tonic, bp.key_mode)
    else:
        target_tonic, target_mode, shift = bp.key_tonic, normalize_mode(bp.key_mode), 0

    if shift != 0:
        t_voc, t_chords = transpose_notes_and_chords(
            bp.vocal_notes, bp.chords, bp.key_tonic, bp.key_mode, target_tonic, target_mode, shift
        )
        t_ins, _ = transpose_notes_and_chords(
            bp.ins_notes, [], bp.key_tonic, bp.key_mode, target_tonic, target_mode, shift
        )
        t_ta, _ = transpose_notes_and_chords(
            list(track_a_notes or []), [], bp.key_tonic, bp.key_mode, target_tonic, target_mode, shift
        )
    else:
        t_voc = [copy.copy(n) for n in bp.vocal_notes]
        t_ins = [copy.copy(n) for n in bp.ins_notes]
        t_ta = [copy.copy(n) for n in (track_a_notes or [])]
        t_chords = list(bp.chords)

    work_bp = copy.copy(bp)
    work_bp.vocal_notes = t_voc
    work_bp.ins_notes = t_ins
    work_bp.chords = t_chords
    work_bp.key_tonic = target_tonic
    work_bp.key_mode = target_mode

    p_conf, g_dis = compute_measure_piano_confidence(
        work_bp.measures, t_ta, piano_wav_path, work_bp.audio_path, ta_rms_ratio, ta_sep_mode=ta_sep_mode
    )
    mel_res = build_continuous_melody(
        work_bp, t_ta if t_ta else None, level=level,
        piano_conf=p_conf if t_ta else None, global_disabled=g_dis, ta_sep_mode=ta_sep_mode,
    )
    solo_source = mel_res.solo_source
    max_slot = bp.measures[-1].slot_end
    # build_continuous_melody already clamped vocal and non-vocal segments independently
    rh_notes = _simplify_melody_monophonic(
        mel_res.notes, max_slot, level, target_tonic, target_mode, clamp_octave=False
    )

    # Preserve vocal-bar register anchor for bass_ceiling so vocal bars stay pitch-identical to v1
    vocal_bars = sorted(m_idx for m_idx, src in mel_res.bar_sources.items() if src == "vocal")
    vocal_bar_set = set(vocal_bars)
    vocal_rh = [
        n for n in rh_notes
        if any(m.index in vocal_bar_set and m.slot_start <= n.slot_on < m.slot_end for m in bp.measures)
    ]
    min_rh_vocal = min((n.midi for n in vocal_rh), default=min((n.midi for n in rh_notes), default=_SOLO_RH_MIN))
    min_rh = min_rh_vocal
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
            # Pick alternating upper chord tone from chord root+intervals (not bass_pc + 7)
            chord_pcs = {(sl.chord.root_pc + iv) % 12 for iv in (sl.chord.intervals or (0, 7))}
            fifth_midi = root_midi
            preferred_pcs = [(sl.chord.root_pc + 7) % 12, sl.chord.root_pc % 12]
            for cand_pc in preferred_pcs + sorted(chord_pcs):
                delta = (cand_pc - (root_midi % 12)) % 12
                if 1 <= delta <= 7 and (root_midi + delta) <= min_rh - 2:
                    fifth_midi = root_midi + delta
                    break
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
        n.pedal_slot_off = None
    out.sort(key=lambda n: (n.slot_on, n.staff, n.midi))

    final_rh = [n for n in out if n.staff == "RH"]
    active_onsets = {n.slot_on for n in final_rh}
    target_topline = {n.slot_on: n.midi for n in final_rh}
    eff_vocal_onsets = {
        n.slot_on for n in final_rh
        if any(m.index in vocal_bar_set and m.slot_start <= n.slot_on < m.slot_end for m in bp.measures)
    }
    meta = {
        "work_bp": work_bp,
        "melody_res": mel_res,
        "bar_sources": mel_res.bar_sources,
        "vocal_bars": vocal_bars,
        "active_melody_onsets": active_onsets,
        "effective_vocal_onsets": eff_vocal_onsets,
        "raw_vocal_onsets": {n.slot_on for n in t_voc},
        "target_topline": target_topline,
        "lyric_coalesce_map": {},
        "coalesced_count": 0,
        "hybrid_fused_bars": 0,
        "low_end_signal_source": "unavailable",
        "low_end_peak_slots": frozenset(),
    }
    return out, t_chords, target_tonic, target_mode, shift, solo_source, meta


_AUDIO_EXTS = (".mp3", ".wav", ".flac", ".ogg", ".oga", ".m4a", ".aac", ".opus", ".wma")

PROFILE_LABELS: dict[str, str] = {
    "original": "Original",
    "accomp_novice": "Easy Accomp (Novice)",
    "accomp_beginner": "Easy Accomp (Beginner)",
    "solo_novice": "Easy Solo (Novice)",
    "solo_beginner": "Easy Solo (Beginner)",
    "solo_standard": "Standard Solo",
    "solo_concert": "Concert Solo",
}


def resolve_song_sources(
    song_id: str,
    results_root: Path,
    audio_path: Path | None = None,
    ss2_dir: Path | None = None,
    stage0_json: Path | None = None,
) -> dict:
    """Resolve raw_transkun.mid, ss2_dir, stage0_json, and original audio_path deterministically."""
    import json
    from pianosheet.common import REPO_ROOT, safe_song_dir, validate_song_id

    validate_song_id(song_id)
    ta_dir = safe_song_dir(results_root / "v2-track-a", song_id)
    tb_dir = safe_song_dir(results_root / "v2-track-b", song_id)
    raw_mid = ta_dir / "raw_transkun.mid"
    ta_report = ta_dir / "report.json"
    tb_report = tb_dir / "report.json"

    # Load existing titles / persisted audio_path from Track A/B report.json
    from pianosheet.score_assets import resolve_song_display_title

    ta_data: dict | None = None
    tb_data: dict | None = None
    persisted_audio: Path | None = None
    for key, rp in (("a", ta_report), ("b", tb_report)):
        if rp.is_file():
            try:
                data = json.loads(rp.read_text(encoding="utf-8"))
                if key == "a":
                    ta_data = data
                else:
                    tb_data = data
                if persisted_audio is None and data.get("audio_path"):
                    cand = Path(str(data["audio_path"]))
                    if cand.is_file():
                        persisted_audio = cand
            except (OSError, json.JSONDecodeError):
                pass
    title: str | None = (
        resolve_song_display_title(song_id, ta_data, tb_data)
        if (ta_data is not None or tb_data is not None)
        else None
    )

    resolved_audio: Path | None = None
    if audio_path is not None and audio_path.is_file():
        resolved_audio = audio_path
    elif persisted_audio is not None:
        resolved_audio = persisted_audio
    else:
        for base_dir in (REPO_ROOT / "audio", results_root / "ui-uploads", results_root / "uploads"):
            if not base_dir.is_dir():
                continue
            for ext in _AUDIO_EXTS:
                cand = base_dir / f"{song_id}{ext}"
                if cand.is_file():
                    resolved_audio = cand
                    break
            if resolved_audio is not None:
                break

    resolved_ss2: Path | None = None
    if ss2_dir is not None and (ss2_dir / "events.json").is_file() and (ss2_dir / "playback.json").is_file():
        resolved_ss2 = ss2_dir
    else:
        for cand in (tb_dir / "ss2", results_root / "stage3-v1-ab" / song_id / "ss2"):
            if (cand / "events.json").is_file() and (cand / "playback.json").is_file():
                resolved_ss2 = cand
                break

    resolved_stage0: Path | None = None
    if stage0_json is not None and stage0_json.is_file():
        resolved_stage0 = stage0_json
    else:
        cand = results_root / f"{song_id}.json"
        if cand.is_file():
            resolved_stage0 = cand

    ta_rms_ratio: float | None = None
    ta_sep_mode: str | None = None
    if isinstance(ta_data, dict):
        sep_doc = ta_data.get("separation")
        if isinstance(sep_doc, dict):
            raw_r = sep_doc.get("rms_ratio")
            if isinstance(raw_r, (int, float)):
                ta_rms_ratio = float(raw_r)
            if isinstance(sep_doc.get("mode"), str):
                ta_sep_mode = sep_doc.get("mode")
    piano_wav = ta_dir / "piano.wav"
    band_mp3 = ta_dir / "stems" / "band.mp3"

    return {
        "song_id": song_id,
        "title": title,
        "ta_dir": ta_dir,
        "tb_dir": tb_dir,
        "ta_report": ta_report if ta_report.is_file() else None,
        "tb_report": tb_report if tb_report.is_file() else None,
        "raw_transkun_mid": raw_mid if raw_mid.is_file() else None,
        "piano_wav": piano_wav if piano_wav.is_file() else None,
        "band_mp3": band_mp3 if band_mp3.is_file() else None,
        "ta_rms_ratio": ta_rms_ratio,
        "ta_sep_mode": ta_sep_mode,
        "ss2_dir": resolved_ss2,
        "stage0_json": resolved_stage0,
        "audio_path": resolved_audio,
    }


def _atomic_write_text(path: Path, text: str) -> None:
    import os

    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(str(tmp), str(path))


def _render_variant_proofread(report: dict) -> str:
    lines = [
        f"# proofread.md — {report['title']} ({report['variant_key']})",
        "",
        "## 1. Summary",
        f"- song_id: `{report['song_id']}` | profile: `{report['profile']}`",
        f"- key: `{report['key']}` (original: `{report['original_key']}`, shift: `{report['transpose_semitones']:+d}` st)",
        f"- meter: `{report['meter']}` | BPM: `{report['bpm']}` | measures: `{report['n_measures']}`",
        f"- fingering: `{report['fingering']}` | solo_source: `{report.get('solo_source')}`",
        f"- notes: LH=`{report['notes_lh']}`, RH=`{report['notes_rh']}`",
        "",
        "## 2. Quality Gates",
        f"- playability_violations: **{len(report['violations'])}**",
    ]
    for v in report["violations"][:10]:
        lines.append(f"  - {v['kind']} @slot {v['slot']}: {v['detail']}")
    rt = report["roundtrip"]["piano"]
    lines.append(
        f"- piano round-trip: `{'PASS' if rt['ok'] else 'FAIL'}` "
        f"(xml {rt['musicxml']['n_got']}/{rt['musicxml']['n_want']}, "
        f"midi {rt['midi']['n_got']}/{rt['midi']['n_want']})"
    )
    lines.append("")
    lines.append("## 3. Outputs")
    for k in ("piano_pdf", "piano_wav", "compare_wav"):
        info = report["outputs"].get(k, {})
        if info.get("ok"):
            lines.append(f"- {k}: `PASS` ({info.get('size_bytes')} B)")
        else:
            lines.append(f"- {k}: `{info.get('skipped') or info.get('error') or 'FAIL'}`")
    lines.append("")
    if isinstance(report.get("solo_metrics"), dict):
        from pianosheet.solo_metrics import format_solo_metrics_markdown

        lines.extend(format_solo_metrics_markdown(report["solo_metrics"]))
    return "\n".join(lines)


def generate_variant(
    song_id: str,
    profile: str,
    key_mode: str = "original",
    fingering: bool | None = None,
    results_root: Path | None = None,
    out_dir: Path | None = None,
    audio_path: Path | None = None,
    ss2_dir: Path | None = None,
    stage0_json: Path | None = None,
    no_pdf: bool = False,
    no_wav: bool = False,
    force: bool = False,
) -> dict:
    """Generate (or return cached) simplified/transposed/fingered piano variant."""
    import json
    import tempfile
    from pianosheet.audio_render import build_sync_map, render_compare_wav, render_pdf, render_wav
    from pianosheet.common import REPO_ROOT, PianoSheetError, safe_song_dir, validate_song_id
    from pianosheet.engrave import (
        build_piano_solo_score,
        build_synced_playback_score,
        export_musicxml_and_midi,
        verify_roundtrip,
    )
    from pianosheet.fingering import assign_fingerings
    from pianosheet.hand_split import split_hands_dp
    from pianosheet.piano_quantize import build_measures_for_track_a, quantize_piano_notes
    from pianosheet.ss2_adapter import load_blueprint_from_ss2
    from pianosheet.transkun_adapter import load_transkun_notes

    if profile not in PROFILES:
        raise PianoSheetError(f"Unsupported profile: {profile!r} (expected {PROFILES})")
    if key_mode not in {"original", "c_am"}:
        raise PianoSheetError(f"Unsupported key_mode: {key_mode!r} (expected 'original' or 'c_am')")

    use_fingering = default_fingering_for_profile(profile) if fingering is None else bool(fingering)
    validate_song_id(song_id)
    r_root = (results_root or (REPO_ROOT / "results")).resolve()
    v_base = (out_dir or (r_root / "v2-variants")).resolve()
    song_var_root = safe_song_dir(v_base, song_id)
    variant_key = make_variant_key(profile, key_mode, use_fingering)

    srcs = resolve_song_sources(song_id, r_root, audio_path=audio_path, ss2_dir=ss2_dir, stage0_json=stage0_json)

    # Alias default original__original__f0 directly to results/v2-track-a/<song_id>/
    if variant_key == "original__original__f0":
        ta_rep_path = srcs["ta_report"]
        if ta_rep_path is None:
            raise PianoSheetError(f"Track A output missing for song_id={song_id!r}")
        rep = json.loads(ta_rep_path.read_text(encoding="utf-8"))
        rep["variant_key"] = variant_key
        rep["profile"] = profile
        rep["key_mode"] = key_mode
        rep["fingering"] = False
        rep["aliased_track_a"] = True
        rep["out_dir"] = str(srcs["ta_dir"])
        return rep

    var_dir = song_var_root / variant_key
    if not var_dir.resolve().is_relative_to(v_base):
        raise PianoSheetError(f"variant path escapes output directory: {variant_key!r}")
    rep_file = var_dir / "report.json"
    pdf_file = var_dir / f"{song_id}.piano.pdf"
    wav_file = var_dir / f"{song_id}.piano.wav"
    xml_file = var_dir / f"{song_id}.piano.musicxml"
    mid_file = var_dir / f"{song_id}.piano.mid"
    sm_file = var_dir / "sync_map.json"
    cache_ok = (
        rep_file.is_file()
        and sm_file.is_file()
        and xml_file.is_file()
        and mid_file.is_file()
        and (no_pdf or pdf_file.is_file())
        and (no_wav or wav_file.is_file())
    )
    if cache_ok and not force:
        try:
            cached_rep = json.loads(rep_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cached_rep = None
        if is_variant_cache_valid(profile, cached_rep):
            cached_rep["cached"] = True  # type: ignore[index]
            cached_rep["out_dir"] = str(var_dir)  # type: ignore[index]
            return cached_rep  # type: ignore[return-value]

    raw_mid = srcs["raw_transkun_mid"]
    res_ss2 = srcs["ss2_dir"]
    res_audio = srcs["audio_path"]
    res_stage0 = srcs["stage0_json"]

    base_title = (srcs["title"] or song_id.replace("_", " ").replace("-", " ").title())
    # Strip trailing " — Piano" so variant label stays clean
    if base_title.endswith(" — Piano"):
        base_title = base_title[: -len(" — Piano")]
    disp_title = f"{base_title} — {PROFILE_LABELS[profile]}"

    def _purge_stale_var_dir_early() -> None:
        import shutil as _shutil

        if var_dir.is_dir():
            old_rep = None
            rp = var_dir / "report.json"
            if rp.is_file():
                try:
                    old_rep = json.loads(rp.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    old_rep = None
            if not is_variant_cache_valid(profile, old_rep):
                _shutil.rmtree(var_dir, ignore_errors=True)

    solo_source: str | None = None
    transpose_shift = 0
    original_key_str = ""
    final_notes: list[ScoreNote] = []
    solo_meta: dict | None = None
    fallback_reason: str | None = None
    orig_pedal_events: list[dict] = []
    ta_sep_mode = srcs.get("ta_sep_mode") or "piano"

    from pianosheet.engrave_markup import (
        derive_chord_pedal_events,
        derive_velocity_dynamics,
        inject_pedal_cc64_midi,
        inject_pedal_directions_xml,
        normalize_pedal_events,
    )
    from pianosheet.piano_denoise import denoise_piano_notes
    from pianosheet.piano_quantize import estimate_key_from_notes

    if profile in {"original", "accomp_novice", "accomp_beginner"}:
        if raw_mid is None:
            raise PianoSheetError(
                f"Profile {profile!r} requires Track A raw_transkun.mid for song_id={song_id!r}"
            )
        raw_notes, tk_stats = load_transkun_notes(raw_mid, min_velocity=8, min_dur_s=0.025)
        measures, bpm, m_num, m_den, tonic, mode, _km, sections, chords, gsrc = (
            build_measures_for_track_a(
                song_id=song_id,
                audio_path=res_audio if res_audio is not None else raw_mid,
                raw_notes=raw_notes,
                ss2_dir=res_ss2,
                stage0_json=res_stage0,
                enable_compound_6_8=True,
            )
        )
        denoised_notes, d_stats = denoise_piano_notes(
            raw_notes, measures, tonic, mode, chords=chords, sep_mode=ta_sep_mode
        )
        if gsrc != "sheetsage2" and d_stats["dropped_total"] > 0 and denoised_notes:
            tonic, mode, _km = estimate_key_from_notes(denoised_notes)
        original_key_str = f"{tonic} {normalize_mode(mode)}"
        is_orig = profile == "original"
        q_notes, _q_stats = quantize_piano_notes(
            denoised_notes,
            measures,
            enable_rolled_chords=is_orig,
            enable_local_triplets=is_orig,
        )
        if is_orig:
            orig_pedal_events = normalize_pedal_events(tk_stats.get("pedal_intervals", []), measures)
        hand_notes, _sp_stats = split_hands_dp(
            q_notes,
            tonic,
            mode,
            measures=measures,
            enable_sustained_memory=True,
            enable_pedal_bridge=(len(orig_pedal_events) == 0),
        )

        if profile == "original":
            work_notes = hand_notes
        else:
            lvl = "novice" if profile == "accomp_novice" else "beginner"
            work_notes = simplify_accomp(hand_notes, measures, tonic, mode, level=lvl)

        work_chords = chords
        out_tonic, out_mode = tonic, normalize_mode(mode)
        if key_mode == "c_am":
            out_tonic, out_mode, transpose_shift = compute_white_key_shift(tonic, mode)
            if transpose_shift != 0:
                work_notes, work_chords = transpose_notes_and_chords(
                    work_notes, work_chords, tonic, mode, out_tonic, out_mode, transpose_shift
                )
        final_notes = assign_fingerings(work_notes) if use_fingering else work_notes
        bp = SongBlueprint(
            song_id=song_id,
            title=disp_title,
            audio_path=res_audio,
            bpm=bpm,
            meter_num=m_num,
            meter_den=m_den,
            key_tonic=out_tonic,
            key_mode=out_mode,
            measures=measures,
            vocal_notes=[],
            ins_notes=[],
            chords=work_chords,
            sections=sections,
            metadata={"profile": profile, "key_mode": key_mode},
        )
    else:
        # All 4 solo_* profiles: load Track A whenever raw_mid exists, aligned to src_bp.measures
        track_a_hand: list[ScoreNote] | None = None
        if res_ss2 is not None:
            src_bp = load_blueprint_from_ss2(
                song_id=song_id,
                ss2_dir=res_ss2,
                audio_path=res_audio,
                title=disp_title,
            )
            if raw_mid is not None:
                raw_notes, _tk = load_transkun_notes(raw_mid, min_velocity=8, min_dur_s=0.025)
                denoised_notes, _ds = denoise_piano_notes(
                    raw_notes, src_bp.measures, src_bp.key_tonic, src_bp.key_mode,
                    chords=src_bp.chords, sep_mode=ta_sep_mode,
                )
                q_notes, _qs = quantize_piano_notes(denoised_notes, src_bp.measures)
                track_a_hand, _ss = split_hands_dp(
                    q_notes, src_bp.key_tonic, src_bp.key_mode,
                    measures=src_bp.measures, enable_sustained_memory=True,
                )
        elif raw_mid is not None:
            raw_notes, _tk = load_transkun_notes(raw_mid, min_velocity=8, min_dur_s=0.025)
            measures, bpm, m_num, m_den, tonic, mode, _km, sections, chords, gsrc = (
                build_measures_for_track_a(
                    song_id=song_id,
                    audio_path=res_audio if res_audio is not None else raw_mid,
                    raw_notes=raw_notes,
                    ss2_dir=None,
                    stage0_json=res_stage0,
                    enable_compound_6_8=True,
                )
            )
            denoised_notes, d_stats = denoise_piano_notes(
                raw_notes, measures, tonic, mode, chords=chords, sep_mode=ta_sep_mode
            )
            if gsrc != "sheetsage2" and d_stats["dropped_total"] > 0 and denoised_notes:
                tonic, mode, _km = estimate_key_from_notes(denoised_notes)
            q_notes, _qs = quantize_piano_notes(denoised_notes, measures)
            track_a_hand, _ss = split_hands_dp(
                q_notes, tonic, mode, measures=measures, enable_sustained_memory=True
            )
            src_bp = SongBlueprint(
                song_id=song_id,
                title=disp_title,
                audio_path=res_audio,
                bpm=bpm,
                meter_num=m_num,
                meter_den=m_den,
                key_tonic=tonic,
                key_mode=mode,
                measures=measures,
                vocal_notes=[],
                ins_notes=[],
                chords=chords,
                sections=sections,
            )
        else:
            raise PianoSheetError(
                f"Profile {profile!r} requires Track B ss2/ or Track A raw_transkun.mid for song_id={song_id!r}"
            )

        original_key_str = f"{src_bp.key_tonic} {normalize_mode(src_bp.key_mode)}"
        if profile in {"solo_novice", "solo_beginner"}:
            lvl = "novice" if profile == "solo_novice" else "beginner"
            work_notes, work_chords, out_tonic, out_mode, transpose_shift, solo_source, solo_meta = (
                _simplify_solo_with_meta(
                    src_bp,
                    track_a_hand,
                    level=lvl,
                    key_mode=key_mode,
                    piano_wav_path=srcs.get("piano_wav"),
                    ta_rms_ratio=srcs.get("ta_rms_ratio"),
                    ta_sep_mode=srcs.get("ta_sep_mode"),
                )
            )
        else:
            from pianosheet.solo_arrange import arrange_solo_piano

            lvl = "standard" if profile == "solo_standard" else "concert"
            if key_mode == "c_am":
                out_tonic, out_mode, transpose_shift = compute_white_key_shift(src_bp.key_tonic, src_bp.key_mode)
            else:
                out_tonic, out_mode, transpose_shift = src_bp.key_tonic, normalize_mode(src_bp.key_mode), 0

            work_bp = copy.copy(src_bp)
            if transpose_shift != 0:
                t_voc, t_chords = transpose_notes_and_chords(
                    src_bp.vocal_notes, src_bp.chords, src_bp.key_tonic, src_bp.key_mode,
                    out_tonic, out_mode, transpose_shift,
                )
                t_ins, _ = transpose_notes_and_chords(
                    src_bp.ins_notes, [], src_bp.key_tonic, src_bp.key_mode,
                    out_tonic, out_mode, transpose_shift,
                )
                t_ta, _ = transpose_notes_and_chords(
                    list(track_a_hand or []), [], src_bp.key_tonic, src_bp.key_mode,
                    out_tonic, out_mode, transpose_shift,
                )
                work_bp.vocal_notes = t_voc
                work_bp.ins_notes = t_ins
                work_bp.chords = t_chords
                work_bp.key_tonic = out_tonic
                work_bp.key_mode = out_mode
            else:
                t_ta = list(track_a_hand or [])
                work_bp.key_tonic = out_tonic
                work_bp.key_mode = out_mode

            try:
                s_res = arrange_solo_piano(
                    work_bp,
                    t_ta if t_ta else None,
                    level=lvl,
                    piano_wav_path=srcs.get("piano_wav"),
                    band_mp3_path=srcs.get("band_mp3"),
                    ta_rms_ratio=srcs.get("ta_rms_ratio"),
                    ta_sep_mode=srcs.get("ta_sep_mode"),
                )
            except Exception:
                _purge_stale_var_dir_early()
                raise
            work_notes = s_res.notes
            work_chords = work_bp.chords
            solo_source = s_res.solo_source
            solo_meta = {
                "work_bp": work_bp,
                "coalesced_mel_notes": s_res.coalesced_mel_notes,
                "bar_sources": s_res.bar_sources,
                "vocal_bars": s_res.vocal_bars,
                "active_melody_onsets": s_res.active_melody_onsets,
                "effective_vocal_onsets": s_res.effective_vocal_onsets,
                "raw_vocal_onsets": s_res.raw_vocal_onsets,
                "target_topline": s_res.target_topline,
                "lyric_coalesce_map": s_res.lyric_coalesce_map,
                "coalesced_count": s_res.coalesced_count,
                "hybrid_fused_bars": s_res.hybrid_fused_bars,
                "low_end_signal_source": s_res.low_end_signal_source,
                "low_end_peak_slots": s_res.low_end_peak_slots,
            }

        final_notes = assign_fingerings(work_notes) if use_fingering else work_notes
        bp = SongBlueprint(
            song_id=song_id,
            title=disp_title,
            audio_path=res_audio,
            bpm=src_bp.bpm,
            meter_num=src_bp.meter_num,
            meter_den=src_bp.meter_den,
            key_tonic=out_tonic,
            key_mode=out_mode,
            measures=src_bp.measures,
            vocal_notes=[],
            ins_notes=[],
            chords=work_chords,
            sections=src_bp.sections,
            metadata={"profile": profile, "key_mode": key_mode, "solo_source": solo_source},
        )

    import os
    import shutil
    import uuid

    staging_dir = song_var_root / f".{variant_key}.staging.{uuid.uuid4().hex[:8]}"
    if not staging_dir.resolve().is_relative_to(v_base):
        raise PianoSheetError(f"staging path escapes output directory: {variant_key!r}")
    staging_dir.mkdir(parents=True, exist_ok=True)
    solo_metrics_doc: dict | None = None

    def _engrave_and_check(cand_notes: list[ScoreNote]) -> tuple[object, list[ScoreNote], list[dict], dict, dict | None, int]:
        emit_dyn = profile in {"original", "solo_standard", "solo_concert"}
        vel_dyns = None if bp.sections else (derive_velocity_dynamics(cand_notes, bp.measures) if emit_dyn else None)
        sc, lg = build_piano_solo_score(
            bp,
            cand_notes,
            emit_section_dynamics=bool(emit_dyn and bp.sections),
            velocity_dynamics=vel_dyns,
        )
        xp = staging_dir / f"{song_id}.piano.musicxml"
        mp = staging_dir / f"{song_id}.piano.mid"
        export_musicxml_and_midi(sc, xp, mp)
        if profile == "original":
            p_events = orig_pedal_events
        elif profile in {"solo_standard", "solo_concert"}:
            p_events = derive_chord_pedal_events(bp.chords, bp.measures, cand_notes)
        else:
            p_events = []
        if p_events:
            inject_pedal_directions_xml(xp, p_events)
            inject_pedal_cc64_midi(mp, p_events, bp.measures)
        rt_doc = verify_roundtrip(xp, mp, lg, bp.bpm, measures=bp.measures)
        viols = check_playability(cand_notes, **PROFILE_LIMITS[profile])
        sm_doc: dict | None = None
        if solo_meta is not None:
            from pianosheet.solo_metrics import compute_solo_metrics

            sm_doc = compute_solo_metrics(
                solo_meta["work_bp"],
                cand_notes,
                profile,
                PROFILE_LIMITS[profile],
                roundtrip_ok=bool(rt_doc.get("ok")),
                active_melody_onsets=solo_meta["active_melody_onsets"],
                effective_vocal_onsets=solo_meta["effective_vocal_onsets"],
                raw_vocal_onsets=solo_meta["raw_vocal_onsets"],
                target_topline=solo_meta["target_topline"],
                bar_sources=solo_meta["bar_sources"],
                coalesced_count=solo_meta["coalesced_count"],
                hybrid_fused_bars=solo_meta["hybrid_fused_bars"],
                low_end_signal_source=solo_meta["low_end_signal_source"],
                low_end_peak_slots=solo_meta["low_end_peak_slots"],
            )
        return sc, lg, viols, rt_doc, sm_doc, len(p_events)

    def _purge_stale_var_dir() -> None:
        if var_dir.is_dir():
            old_rep = None
            rp = var_dir / "report.json"
            if rp.is_file():
                try:
                    old_rep = json.loads(rp.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    old_rep = None
            if not is_variant_cache_valid(profile, old_rep):
                shutil.rmtree(var_dir, ignore_errors=True)

    try:
        score, _logical, violations, rt, solo_metrics_doc, pedal_ev_count = _engrave_and_check(final_notes)

        if solo_meta is not None:
            from pianosheet.solo_metrics import solo_hard_gates_ok

            ok_gates, fail_reasons = solo_hard_gates_ok(solo_metrics_doc)  # type: ignore[arg-type]
            if not ok_gates and profile in {"solo_standard", "solo_concert"}:
                fallback_reason = "; ".join(fail_reasons)
                from pianosheet.solo_arrange import MelodyBuildResult, build_safe_solo_fallback

                fb_mel_src = solo_meta.get("coalesced_mel_notes") or [
                    n for n in final_notes if n.staff == "RH" and n.voice == 1 and n.slot_on in solo_meta["active_melody_onsets"]
                ]
                mel_for_fb = MelodyBuildResult(
                    notes=fb_mel_src,
                    active_melody_onsets=solo_meta["active_melody_onsets"],
                    target_topline=solo_meta["target_topline"],
                    bar_sources=solo_meta["bar_sources"],
                    solo_source=solo_source or "track_b_vocal",
                    vocal_bar_count=len(solo_meta["vocal_bars"]),
                    ins_filled_bar_count=0,
                    vocal_register_anchor=None,
                )
                fb_notes = build_safe_solo_fallback(solo_meta["work_bp"], mel_for_fb)
                final_notes = assign_fingerings(fb_notes) if use_fingering else fb_notes
                for fn in staging_dir.iterdir():
                    if fn.is_file():
                        fn.unlink(missing_ok=True)
                score, _logical, violations, rt, solo_metrics_doc, pedal_ev_count = _engrave_and_check(final_notes)
                ok_gates, fail_reasons = solo_hard_gates_ok(solo_metrics_doc)  # type: ignore[arg-type]

            if not ok_gates:
                raise PianoSheetError(f"Solo arrangement Hard Gates failed for {song_id}/{variant_key}: {'; '.join(fail_reasons)}")

        xml_path = staging_dir / f"{song_id}.piano.musicxml"
        pdf_path = staging_dir / f"{song_id}.piano.pdf"

        outputs: dict[str, dict] = {}
        outputs["piano_pdf"] = {"skipped": "--no-pdf"} if no_pdf else render_pdf(xml_path, pdf_path)

        if no_wav:
            outputs["piano_wav"] = {"skipped": "--no-wav"}
            outputs["compare_wav"] = {"skipped": "--no-wav"}
        else:
            piano_wav = staging_dir / f"{song_id}.piano.wav"
            outputs["piano_wav"] = render_wav(xml_path, piano_wav)
            if transpose_shift != 0:
                outputs["compare_wav"] = {"skipped": "transposed key (c_am)"}
            elif bp.audio_path is not None and bp.audio_path.is_file() and bp.measures:
                synced_score = build_synced_playback_score(score, bp.measures, strip_vocal=False)
                compare_wav = staging_dir / f"{song_id}.compare.wav"
                with tempfile.TemporaryDirectory() as td:
                    synced_xml = Path(td) / "synced.musicxml"
                    synced_score.write("musicxml", fp=str(synced_xml))
                    outputs["compare_wav"] = render_compare_wav(
                        synced_xml, bp.audio_path, compare_wav, bp.measures[0]
                    )
            else:
                outputs["compare_wav"] = {"skipped": "no original audio file"}

        report: dict = {
            "song_id": song_id,
            "variant_key": variant_key,
            "profile": profile,
            "key_mode": key_mode,
            "fingering": use_fingering,
            "title": bp.title,
            "audio_path": str(bp.audio_path) if bp.audio_path else None,
            "original_key": original_key_str,
            "key": f"{bp.key_tonic} {bp.key_mode}",
            "transpose_semitones": transpose_shift,
            "meter": f"{bp.meter_num}/{bp.meter_den}",
            "bpm": round(bp.bpm),
            "bpm_raw": bp.bpm,
            "n_measures": len(bp.measures),
            "solo_source": solo_source,
            "notes_lh": sum(1 for n in final_notes if n.staff == "LH"),
            "notes_rh": sum(1 for n in final_notes if n.staff == "RH"),
            "violations": violations,
            "roundtrip": {"piano": rt},
            "outputs": outputs,
            "cached": False,
            "aliased_track_a": False,
            "algo_version": SOLO_ALGO_VERSION if profile.startswith("solo_") else ACCOMP_ALGO_VERSION,
            "pedal_events_count": pedal_ev_count,
        }
        if solo_meta is not None:
            report["vocal_bars"] = solo_meta["vocal_bars"]
            report["lyric_anchor_slots"] = sorted(solo_meta["effective_vocal_onsets"])
            report["lyric_coalesce_map"] = {str(k): int(v) for k, v in sorted(solo_meta["lyric_coalesce_map"].items())}
            if fallback_reason is not None:
                report["fallback_reason"] = fallback_reason
            report["solo_metrics"] = solo_metrics_doc

        _atomic_write_text(staging_dir / "report.json", json.dumps(report, ensure_ascii=False, indent=2))
        shift_s = float(outputs.get("compare_wav", {}).get("shift_s", 0.0) or 0.0)
        _atomic_write_text(
            staging_dir / "sync_map.json",
            json.dumps(build_sync_map(bp.measures, bp.bpm, shift_s), ensure_ascii=False, indent=2),
        )
        _atomic_write_text(staging_dir / "proofread.md", _render_variant_proofread(report))

        # Atomic directory swap publish
        old_dir: Path | None = None
        if var_dir.exists():
            old_dir = v_base / song_id / f".{variant_key}.old.{uuid.uuid4().hex[:8]}"
            os.replace(str(var_dir), str(old_dir))
        os.replace(str(staging_dir), str(var_dir))
        if old_dir is not None and old_dir.exists():
            shutil.rmtree(old_dir, ignore_errors=True)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        _purge_stale_var_dir()
        raise

    report["out_dir"] = str(var_dir)
    return report


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys
    from pianosheet.common import REPO_ROOT, PianoSheetError, safe_song_dir, validate_song_id

    parser = argparse.ArgumentParser(
        description="PianoSheet Beginner Simplification, White-Key Transposition & Fingering CLI"
    )
    parser.add_argument("--song-id", default=None)
    parser.add_argument("--profile", choices=list(PROFILES), default="solo_novice")
    parser.add_argument("--key-mode", choices=["original", "c_am"], default="original")
    fg = parser.add_mutually_exclusive_group()
    fg.add_argument("--fingering", dest="fingering", action="store_true", default=None)
    fg.add_argument("--no-fingering", dest="fingering", action="store_false")
    parser.add_argument("--audio", type=Path, default=None)
    parser.add_argument("--ss2-dir", type=Path, default=None)
    parser.add_argument("--stage0-json", type=Path, default=None)
    parser.add_argument("--results-root", type=Path, default=REPO_ROOT / "results")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--no-pdf", action="store_true")
    parser.add_argument("--no-wav", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)

    if args.self_test:
        from pianosheet.selftest_simplify import run_self_test

        return run_self_test()

    if not args.song_id:
        print("Error: specify --song-id or --self-test", file=sys.stderr)
        return 2

    try:
        rep = generate_variant(
            song_id=args.song_id,
            profile=args.profile,
            key_mode=args.key_mode,
            fingering=args.fingering,
            results_root=args.results_root,
            out_dir=args.out_dir,
            audio_path=args.audio,
            ss2_dir=args.ss2_dir,
            stage0_json=args.stage0_json,
            no_pdf=args.no_pdf,
            no_wav=args.no_wav,
            force=args.force,
        )
        ok = len(rep["violations"]) == 0 and rep["roundtrip"]["piano"]["ok"]
        print(
            f"[{rep['variant_key']}] key={rep['key']} (shift={rep['transpose_semitones']:+d}) "
            f"notes={rep['notes_lh']}LH/{rep['notes_rh']}RH src={rep.get('solo_source')} "
            f"fing={rep['fingering']} viol={len(rep['violations'])} rt={rep['roundtrip']['piano']['ok']} "
            f"pdf={rep['outputs'].get('piano_pdf', {}).get('pages', rep['outputs'].get('piano_pdf', {}).get('skipped'))}p "
            f"cmp={rep['outputs'].get('compare_wav', {}).get('duration_s', rep['outputs'].get('compare_wav', {}).get('skipped'))}"
        )
        return 0 if ok else 1
    except PianoSheetError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    import sys

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

