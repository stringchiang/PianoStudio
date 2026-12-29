"""Route A solo piano arrangement engine: hybrid Track A+B fusion & multi-layer texture."""
from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path

from pianosheet.arrange import _build_chord_slices
from pianosheet.chords import spell_midi_in_key
from pianosheet.common import (
    MeasureInfo,
    ParsedChord,
    PianoSheetError,
    ScoreNote,
    SongBlueprint,
)
from pianosheet.solo_features import (
    LowEndGroove,
    MeasurePianoConf,
    MelodyBuildResult,
    build_continuous_melody,
    coalesce_repeated_melody_notes,
    compute_measure_piano_confidence,
    extract_low_end_groove,
    nearest_active_melody_onset,
)

__all__ = [
    "PROFILE_BROKEN_LH_SPAN",
    "LowEndGroove",
    "MeasurePianoConf",
    "MelodyBuildResult",
    "SoloArrangeResult",
    "arrange_solo_piano",
    "build_continuous_melody",
    "build_safe_solo_fallback",
    "coalesce_repeated_melody_notes",
    "compute_measure_piano_confidence",
    "extract_low_end_groove",
    "nearest_active_melody_onset",
    "sanitize_solo_notes",
]

PROFILE_BROKEN_LH_SPAN: dict[str, int] = {
    "solo_novice": 0,
    "solo_beginner": 7,
    "solo_standard": 16,
    "solo_concert": 16,
}

_LEVEL_LIMITS: dict[str, tuple[int, int, int, int]] = {
    "standard": (3, 10, 2, 12),
    "concert": (4, 12, 3, 12),
}


@dataclass(frozen=True)
class SoloArrangeResult:
    notes: list[ScoreNote]
    solo_source: str
    bar_sources: dict[int, str]
    vocal_bars: list[int]
    active_melody_onsets: set[int]
    effective_vocal_onsets: set[int]
    target_topline: dict[int, int]
    lyric_coalesce_map: dict[int, int]
    coalesced_count: int
    hybrid_fused_bars: int
    low_end_signal_source: str
    low_end_peak_slots: frozenset[int]
    raw_vocal_onsets: set[int]
    coalesced_mel_notes: list[ScoreNote] = None  # type: ignore[assignment]


def _is_compound_b9_clash(top: int, p: int) -> bool:
    """Exact compound flat-9 clash rejection when p <= top - 3 (allows M7 = 11 semitones)."""
    diff = top - p
    return diff >= 13 and (diff % 12) == 1


def _place_bass_root(pc: int, lo: int = 36, hi: int = 52) -> int:
    cands = [o + (pc % 12) for o in (24, 36, 48) if lo <= o + (pc % 12) <= hi]
    if cands:
        return cands[0] if cands[0] >= 36 else cands[-1]
    return max(24, min(hi, 36 + (pc % 12)))


def _active_chord_at(slot: int, slices: list) -> ParsedChord | None:
    for sl in slices:
        if sl.slot_on <= slot < sl.slot_off:
            return sl.chord
    return None


def _chord_pcs(ch: ParsedChord | None) -> set[int]:
    if ch is None or ch.is_rest:
        return set()
    return {(ch.root_pc + iv) % 12 for iv in (ch.intervals or (0, 4, 7))}


def _fold_or_replace_pitch(
    raw_p: int,
    top: int,
    bass_midi: int,
    used_pcs: set[int],
    chord_pcs: set[int],
) -> int | None:
    """Shift conflicting Track A pitch down by octaves <= top - 3, respecting b9 & bass rules."""
    p = raw_p
    while p > top - 3:
        p -= 12

    def _ok(cand: int) -> bool:
        if cand < 36 or cand > top - 3:
            return False
        if bass_midi >= 0 and cand < bass_midi and cand < 48:
            return False
        if (cand % 12) in used_pcs and cand != bass_midi and cand != bass_midi - 12:
            return False
        if _is_compound_b9_clash(top, cand):
            return False
        return True

    if _ok(p):
        return p
    lo_c = max(48, bass_midi + 5) if bass_midi >= 0 else 48
    cands = [
        c for c in range(top - 3, lo_c - 1, -1)
        if (not chord_pcs or (c % 12) in chord_pcs) and _ok(c)
    ]
    return cands[0] if cands else None


def _fuse_measure_beta(
    m: MeasureInfo,
    ta_notes: list[ScoreNote],
    mel_notes: list[ScoreNote],
    active_onsets: set[int],
    target_topline: dict[int, int],
    slices: list,
    level: str,
    max_rh_notes: int,
    max_rh_span: int,
    max_lh_notes: int,
) -> list[ScoreNote]:
    """Scheme Beta (Breathing Dialogue) fusion for one confident Track A measure."""
    out: list[ScoreNote] = []
    bar_ta = [copy.copy(n) for n in ta_notes if m.slot_start <= n.slot_on < m.slot_end]
    bar_ta.sort(key=lambda n: (n.slot_on, n.midi))
    max_rh_inner = 1 if level == "standard" else 2
    sorted_active = sorted(active_onsets)

    by_on: dict[int, list[ScoreNote]] = {}
    for nt in bar_ta:
        nt.pedal_slot_off = None
        by_on.setdefault(nt.slot_on, []).append(nt)

    def _held_melody_at(slot: int) -> ScoreNote | None:
        for mn in mel_notes:
            if mn.slot_on <= slot < mn.slot_off:
                return mn
        return None

    emitted_lh = False
    for s_on, grp in sorted(by_on.items()):
        ch = _active_chord_at(s_on, slices)
        c_pcs = _chord_pcs(ch)
        bass_midi = _place_bass_root(ch.bass_pc if ch.bass_pc >= 0 else ch.root_pc) if ch else -1
        hit = nearest_active_melody_onset(s_on, active_onsets, target_topline, window=1)
        nxt_mel_on = next((ao for ao in sorted_active if ao > s_on), m.slot_end)

        lh_cands = [n for n in grp if n.staff == "LH" or n.midi < 55]
        rh_cands = [n for n in grp if n not in lh_cands]

        if hit is not None:
            _t_near, top = hit
            lh_picked: list[ScoreNote] = []
            for ln in sorted(lh_cands, key=lambda x: x.midi):
                if len(lh_picked) >= max_lh_notes:
                    break
                p = ln.midi
                while p >= top - 2 and p - 12 >= 28:
                    p -= 12
                if p < 28 or p >= top - 2 or _is_compound_b9_clash(top, p):
                    continue
                if lh_picked and (p - lh_picked[0].midi) > 12:
                    continue
                ln.midi = p
                ln.staff = "LH"
                ln.voice = 1
                ln.reason = "fused_lh"
                ln.slot_off = min(ln.slot_off, m.slot_end)
                lh_picked.append(ln)
            out.extend(lh_picked)
            if lh_picked:
                emitted_lh = True

            used_pcs: set[int] = {top % 12}
            for ln in lh_picked:
                used_pcs.add(ln.midi % 12)
            inner_picked: list[ScoreNote] = []
            for rn in sorted(rh_cands, key=lambda x: (-x.velocity, x.midi)):
                if len(inner_picked) >= max_rh_inner or len(inner_picked) + 1 >= max_rh_notes:
                    break
                fp = _fold_or_replace_pitch(rn.midi, top, bass_midi, used_pcs, c_pcs)
                if fp is None or (top - fp) > max_rh_span:
                    continue
                rn.midi = fp
                rn.staff = "RH"
                rn.voice = 2
                rn.reason = "fused_rh_inner"
                rn.slot_off = min(rn.slot_off, m.slot_end)
                if rn.slot_off > rn.slot_on:
                    inner_picked.append(rn)
                    used_pcs.add(fp % 12)
            out.extend(inner_picked)
        else:
            held = _held_melody_at(s_on)
            allow_fill = (held is None) or ((s_on - held.slot_on) >= 4)
            lh_picked = []
            for ln in sorted(lh_cands, key=lambda x: x.midi):
                if len(lh_picked) >= max_lh_notes:
                    break
                if lh_picked and (ln.midi - lh_picked[0].midi) > 12:
                    continue
                ln.staff = "LH"
                ln.voice = 1
                ln.reason = "fused_lh"
                ln.slot_off = min(ln.slot_off, m.slot_end)
                lh_picked.append(ln)
            out.extend(lh_picked)
            if lh_picked:
                emitted_lh = True

            if allow_fill:
                for rn in sorted(rh_cands, key=lambda x: (-x.midi, -x.velocity))[:max_rh_inner]:
                    rn.staff = "RH"
                    rn.voice = 2
                    rn.reason = "fused_fill"
                    rn.slot_off = min(rn.slot_off, m.slot_end)
                    if held is not None and rn.midi >= held.midi + 3:
                        if level == "concert" and (rn.midi - held.midi) <= max_rh_span:
                            rn.slot_off = min(rn.slot_off, nxt_mel_on)
                        else:
                            while rn.midi > held.midi - 3 and rn.midi - 12 >= 48:
                                rn.midi -= 12
                            rn.slot_off = min(rn.slot_off, nxt_mel_on)
                    elif held is not None and rn.midi > held.midi:
                        rn.slot_off = min(rn.slot_off, nxt_mel_on)
                    if rn.midi > target_topline.get(nxt_mel_on, 127):
                        rn.slot_off = min(rn.slot_off, nxt_mel_on)
                    if rn.slot_off > rn.slot_on:
                        out.append(rn)

    if not emitted_lh:
        for sl in slices:
            if sl.measure_index != m.index:
                continue
            r_midi = _place_bass_root(sl.chord.bass_pc if sl.chord.bass_pc >= 0 else sl.chord.root_pc)
            out.append(ScoreNote(sl.slot_on, sl.slot_off, r_midi, "LH", 68, "inferred", "fused_lh_backfill", voice=1))
    return out


def _pick_chord_tone_below(
    top: int,
    chord: ParsedChord | None,
    min_midi: int,
    max_span: int,
    prefer_intervals: tuple[int, ...],
) -> int | None:
    c_pcs = _chord_pcs(chord)
    for iv in prefer_intervals:
        cand = top - iv
        if cand >= min_midi and (top - cand) <= max_span and (not c_pcs or (cand % 12) in c_pcs) and not _is_compound_b9_clash(top, cand):
            return cand
    for cand in range(top - 3, max(min_midi, top - max_span) - 1, -1):
        if (not c_pcs or (cand % 12) in c_pcs) and not _is_compound_b9_clash(top, cand):
            return cand
    return None


def _build_broken_arp_pitches(ch: ParsedChord, max_broken_span: int = 16) -> list[int]:
    """Build 1-5-8 or 1-5-10 sequential LH arpeggio pitches within max_broken_span."""
    bass_pc = ch.bass_pc if ch.bass_pc >= 0 else ch.root_pc
    root = _place_bass_root(bass_pc, 36, 48)
    fifth = root + ((ch.root_pc + 7 - root) % 12)
    if fifth <= root:
        fifth += 12
    octave = root + 12
    third_pc = (ch.root_pc + (3 if "min" in ch.quality or "dim" in ch.quality else 4)) % 12
    tenth = root + 12 + ((third_pc - (root % 12)) % 12)
    if tenth - root > max_broken_span:
        tenth = octave
    if fifth - root > 12:
        fifth = octave
    return [root, fifth, octave, tenth]


def _generate_measure_texture(
    m: MeasureInfo,
    mel_notes: list[ScoreNote],
    slices: list,
    level: str,
    groove: LowEndGroove,
    max_rh_notes: int,
    max_rh_span: int,
) -> list[ScoreNote]:
    """Stage 4: Multi-layer rule-based solo texture for one non-fused measure."""
    out: list[ScoreNote] = []
    sec = (m.structure or "").strip().lower()
    bar_slices = [sl for sl in slices if sl.measure_index == m.index]
    is_compound = m.meter_den == 8 and m.meter_num in {6, 9, 12}
    step = 2
    broken_lim = PROFILE_BROKEN_LH_SPAN.get(f"solo_{level}", 16)

    for sl in bar_slices:
        dur = sl.slot_off - sl.slot_on
        if dur <= 0:
            continue
        root, fifth, octave, tenth = _build_broken_arp_pitches(sl.chord, broken_lim)

        if sec == "chorus":
            lh_pair = (root, octave) if (level == "concert" and octave - root <= 12) else (root, fifth if fifth - root <= 12 else root)
            lh_pair = tuple(dict.fromkeys(lh_pair))
            bar_peaks = sorted(s for s in groove.peak_slots if sl.slot_on <= s < sl.slot_off)
            if bar_peaks:
                pts = sorted({sl.slot_on, *bar_peaks})
                for i, p_on in enumerate(pts):
                    p_off = pts[i + 1] if i + 1 < len(pts) else sl.slot_off
                    if p_off > p_on:
                        for lp in lh_pair:
                            out.append(ScoreNote(p_on, p_off, lp, "LH", 82 if i == 0 else 76, "inferred", "solo_lh_chorus", voice=1))
            elif dur >= 12:
                for p_on, p_off, vel in ((sl.slot_on, sl.slot_on + 6, 84), (sl.slot_on + 6, sl.slot_on + 8, 74), (sl.slot_on + 8, sl.slot_off, 80)):
                    for lp in lh_pair:
                        out.append(ScoreNote(p_on, p_off, lp, "LH", vel, "inferred", "solo_lh_chorus", voice=1))
            else:
                for lp in lh_pair:
                    out.append(ScoreNote(sl.slot_on, sl.slot_off, lp, "LH", 80, "inferred", "solo_lh_chorus", voice=1))
        elif sec in {"pre-chorus", "prechorus", "bridge"}:
            pat = [root, fifth, octave, fifth]
            cur, idx = sl.slot_on, 0
            while cur < sl.slot_off:
                nxt = min(sl.slot_off, cur + step)
                out.append(ScoreNote(cur, nxt, pat[idx % len(pat)], "LH", 76 if idx % 2 == 0 else 70, "inferred", "solo_lh_arp", voice=1))
                cur, idx = nxt, idx + 1
        else:
            if is_compound:
                pat = [root, fifth, tenth]
            elif dur >= 8:
                pat = [root, fifth, tenth if tenth != octave else octave, fifth]
            else:
                pat = [root, fifth]
            cur, idx = sl.slot_on, 0
            while cur < sl.slot_off:
                nxt = min(sl.slot_off, cur + step)
                out.append(ScoreNote(cur, nxt, pat[idx % len(pat)], "LH", 72 if idx % 2 == 0 else 66, "inferred", "solo_lh_arp", voice=1))
                cur, idx = nxt, idx + 1

    bar_mel = [n for n in mel_notes if m.slot_start <= n.slot_on < m.slot_end]
    for mn in bar_mel:
        ch = _active_chord_at(mn.slot_on, slices)
        top = mn.midi
        rel = mn.slot_on - m.active_slot_start
        is_strong = (rel % 4 == 0)
        if sec == "chorus":
            if level == "concert" and top - 12 >= 48 and max_rh_span >= 12:
                out.append(ScoreNote(mn.slot_on, mn.slot_off, top - 12, "RH", max(60, mn.velocity - 8), "inferred", "solo_rh_oct", voice=1))
            if max_rh_notes >= 3:
                inner = _pick_chord_tone_below(top, ch, 52, min(max_rh_span, 9), (4, 3, 7, 8, 9))
                if inner is not None and inner != top - 12:
                    out.append(ScoreNote(mn.slot_on, mn.slot_off, inner, "RH", max(56, mn.velocity - 14), "inferred", "solo_rh_harm", voice=1))
        elif sec in {"pre-chorus", "prechorus", "bridge"} and (is_strong or mn.dur_slots >= 4):
            inner = _pick_chord_tone_below(top, ch, 52, max_rh_span, (8, 9, 4, 3, 7))
            if inner is not None:
                out.append(ScoreNote(mn.slot_on, min(mn.slot_off, m.slot_end), inner, "RH", max(55, mn.velocity - 16), "inferred", "solo_rh_v2", voice=2))
        elif sec in {"verse", "intro", "outro"} and is_strong and mn.dur_slots >= 4:
            inner = _pick_chord_tone_below(top, ch, 52, max_rh_span, (9, 8, 4, 3))
            if inner is not None:
                # Keep shorter dyads in voice=2 so voice=1 cross-barline melody ties stay intact
                dyad_off = min(mn.slot_off, m.slot_end)
                v_id = 2 if (level == "concert" or dyad_off != mn.slot_off) else 1
                out.append(ScoreNote(mn.slot_on, dyad_off, inner, "RH", max(54, mn.velocity - 18), "inferred", "solo_rh_dyad", voice=v_id))
    return out


def sanitize_solo_notes(
    notes: list[ScoreNote],
    measures: list[MeasureInfo],
    active_melody_onsets: set[int],
    target_topline: dict[int, int],
    key_tonic: str,
    key_mode: str,
    max_rh_notes: int,
    max_rh_span: int,
    max_lh_notes: int,
    max_lh_span: int,
) -> list[ScoreNote]:
    """Enforce sounding-interval Topline, playability limits, non-crossing & music21 2-voice tie safety."""
    work = [copy.copy(n) for n in notes if n.slot_off > n.slot_on and 21 <= n.midi <= 108]
    for n in work:
        n.pedal_slot_off = None

    cleaned: list[ScoreNote] = []
    for n in work:
        if n.staff == "RH":
            if n.slot_on in target_topline and n.midi > target_topline[n.slot_on]:
                continue
            cross_ts = [t for t in active_melody_onsets if n.slot_on < t < n.slot_off and n.midi > target_topline[t]]
            if cross_ts:
                n.slot_off = min(cross_ts)
            if n.slot_off <= n.slot_on:
                continue
        cleaned.append(n)

    def _is_target(n: ScoreNote) -> bool:
        return n.staff == "RH" and n.voice == 1 and n.slot_on in target_topline and n.midi == target_topline[n.slot_on]

    def _prune_staff(items: list[ScoreNote], max_n: int, max_s: int, staff: str) -> list[ScoreNote]:
        def _prio(x: ScoreNote) -> tuple:
            if staff == "RH":
                return (3 if _is_target(x) else (1 if x.voice == 1 else 0), x.velocity, x.midi)
            return (1 if x.voice == 1 else 0, -x.midi, x.velocity)

        onsets = sorted({x.slot_on for x in items})
        alive = set(range(len(items)))
        for s in onsets:
            idxs = [i for i in alive if items[i].slot_on <= s < items[i].slot_off]
            while len(idxs) > max_n:
                dc = min((i for i in idxs if not _is_target(items[i])), key=lambda i: _prio(items[i]), default=None)
                if dc is None:
                    break
                alive.remove(dc)
                idxs.remove(dc)
            while idxs and (max(items[i].midi for i in idxs) - min(items[i].midi for i in idxs)) > max_s:
                dc = min((i for i in idxs if not _is_target(items[i])), key=lambda i: _prio(items[i]), default=None)
                if dc is None:
                    break
                alive.remove(dc)
                idxs.remove(dc)
        return [items[i] for i in sorted(alive)]

    rh = _prune_staff([n for n in cleaned if n.staff == "RH"], max_rh_notes, max_rh_span, "RH")
    lh = _prune_staff([n for n in cleaned if n.staff == "LH"], max_lh_notes, max_lh_span, "LH")

    safe_lh: list[ScoreNote] = []
    shifted_lh = False
    for ln in lh:
        while any(rn.slot_on < ln.slot_off and ln.slot_on < rn.slot_off and ln.midi >= rn.midi for rn in rh) and ln.midi - 12 >= 21:
            ln.midi -= 12
            shifted_lh = True
        if not any(rn.slot_on < ln.slot_off and ln.slot_on < rn.slot_off and ln.midi >= rn.midi for rn in rh):
            safe_lh.append(ln)
    if shifted_lh:
        safe_lh = _prune_staff(safe_lh, max_lh_notes, max_lh_span, "LH")

    merged: list[ScoreNote] = []
    for src in (rh, safe_lh):
        for vid in (1, 2):
            v_notes = [n for n in src if n.voice == vid]
            if not v_notes:
                continue
            by_on: dict[int, list[ScoreNote]] = {}
            for n in v_notes:
                by_on.setdefault(n.slot_on, []).append(n)
            ons = sorted(by_on)
            for idx, s_on in enumerate(ons):
                nxt_on = ons[idx + 1] if idx + 1 < len(ons) else None
                dedup: dict[int, ScoreNote] = {}
                for n in by_on[s_on]:
                    prev = dedup.get(n.midi)
                    if prev is None or n.slot_off > prev.slot_off:
                        dedup[n.midi] = n
                cluster = list(dedup.values())
                if not cluster:
                    continue
                # Unify slot_off within every (staff, voice, slot_on) chord cluster
                # so music21 _emit_single_voice never drops notes or creates unclosed ties.
                unified_off = min(n.slot_off for n in cluster)
                if nxt_on is not None:
                    unified_off = min(unified_off, nxt_on)
                for n in cluster:
                    n.slot_off = unified_off
                    if n.slot_off > n.slot_on:
                        merged.append(n)

    # 4b. Cross-voice same-pitch overlap resolution (Voice 1 always wins)
    # Prevents music21 MIDI exporter from truncating earlier same-pitch notes on the same channel.
    no_cv_overlap: list[ScoreNote] = []
    for staff in ("RH", "LH"):
        v1_notes = [n for n in merged if n.staff == staff and n.voice == 1]
        v2_notes = [n for n in merged if n.staff == staff and n.voice == 2]
        v2_kept: list[ScoreNote] = []
        for n2 in v2_notes:
            clashes = [
                n1 for n1 in v1_notes
                if n1.midi == n2.midi and n1.slot_on < n2.slot_off and n2.slot_on < n1.slot_off
            ]
            if not clashes:
                v2_kept.append(n2)
                continue
            if any(n1.slot_on <= n2.slot_on for n1 in clashes):
                continue
            n2.slot_off = min(n1.slot_on for n1 in clashes)
            if n2.slot_off > n2.slot_on:
                v2_kept.append(n2)
        # Re-unify slot_off within any remaining (staff, 2, slot_on) chord cluster
        v2_by_on: dict[int, list[ScoreNote]] = {}
        for n2 in v2_kept:
            v2_by_on.setdefault(n2.slot_on, []).append(n2)
        v2_final: list[ScoreNote] = []
        for _s_on, cl in v2_by_on.items():
            u_off = min(x.slot_off for x in cl)
            for x in cl:
                x.slot_off = u_off
                if x.slot_off > x.slot_on:
                    v2_final.append(x)
        no_cv_overlap.extend(v1_notes)
        no_cv_overlap.extend(v2_final)
    merged = no_cv_overlap

    # music21 10.5.2 cross-barline 2-voice tie safety
    bar_ends = sorted(m.slot_end for m in measures)
    for n in merged:
        if n.voice == 2:
            for m in measures:
                if m.slot_start <= n.slot_on < m.slot_end and n.slot_off > m.slot_end:
                    n.slot_off = m.slot_end
                    break
    merged = [n for n in merged if n.slot_off > n.slot_on]

    for staff in ("RH", "LH"):
        st_notes = [n for n in merged if n.staff == staff]
        if not st_notes:
            continue
        for b_end in bar_ends:
            v1_cross = [n for n in st_notes if n.voice == 1 and n.slot_on < b_end < n.slot_off]
            if not v1_cross:
                continue
            min_v1_on = min(n.slot_on for n in v1_cross)
            v2_blockers = [n for n in st_notes if n.voice == 2 and min_v1_on < n.slot_on < b_end]
            for b in v2_blockers:
                if b in merged:
                    merged.remove(b)
                st_notes.remove(b)
            for n in v1_cross:
                if any(o.voice == 1 and n.slot_on < o.slot_on < b_end for o in st_notes):
                    n.slot_off = max(n.slot_on + 1, b_end)

    for n in merged:
        n.spelling = spell_midi_in_key(n.midi, key_tonic, key_mode)
        n.pedal_slot_off = None
    merged.sort(key=lambda n: (n.slot_on, n.staff, n.voice, n.midi))
    return merged


def build_safe_solo_fallback(
    bp: SongBlueprint,
    melody: MelodyBuildResult,
    max_lh_span: int = 12,
) -> list[ScoreNote]:
    """Deterministic safe fallback: monophonic RH Voice 1 melody + single-note LH chord roots."""
    out = [copy.copy(n) for n in melody.notes]
    for sl in _build_chord_slices(bp):
        if sl.slot_off <= sl.slot_on:
            continue
        r_midi = _place_bass_root(sl.chord.bass_pc if sl.chord.bass_pc >= 0 else sl.chord.root_pc, 36, 48)
        out.append(ScoreNote(sl.slot_on, sl.slot_off, r_midi, "LH", 68, "inferred", "safe_fallback_lh", voice=1))
    return sanitize_solo_notes(
        out, bp.measures, melody.active_melody_onsets, melody.target_topline,
        bp.key_tonic, bp.key_mode,
        max_rh_notes=1, max_rh_span=0, max_lh_notes=1, max_lh_span=min(12, max_lh_span),
    )


def arrange_solo_piano(
    bp: SongBlueprint,
    track_a_notes: list[ScoreNote] | None,
    level: str,
    piano_wav_path: Path | None = None,
    band_mp3_path: Path | None = None,
    ta_rms_ratio: float | None = None,
    ta_sep_mode: str | None = None,
) -> SoloArrangeResult:
    """Run full Route A Stage 0-5 solo piano arrangement pipeline."""
    if level not in _LEVEL_LIMITS:
        raise PianoSheetError(f"Unsupported solo_arrange level: {level!r}")
    max_rh_n, max_rh_s, max_lh_n, max_lh_s = _LEVEL_LIMITS[level]

    ta_list = list(track_a_notes or [])
    p_conf, global_disabled = compute_measure_piano_confidence(
        bp.measures, ta_list, piano_wav_path, bp.audio_path, ta_rms_ratio, ta_sep_mode=ta_sep_mode
    )
    groove = extract_low_end_groove(bp.measures, band_mp3_path, bp.audio_path)

    mel_res = build_continuous_melody(
        bp, ta_list, level=level, piano_conf=p_conf, global_disabled=global_disabled, ta_sep_mode=ta_sep_mode
    )
    raw_vocal_onsets = {n.slot_on for n in bp.vocal_notes}

    mel_notes, coalesced_count, coalesce_map = coalesce_repeated_melody_notes(mel_res.notes, bp.measures)
    active_onsets = {n.slot_on for n in mel_notes}
    target_topline = {n.slot_on: n.midi for n in mel_notes}
    vocal_bars = sorted(m_idx for m_idx, src in mel_res.bar_sources.items() if src == "vocal")
    vocal_bar_set = set(vocal_bars)
    eff_vocal_onsets = {
        n.slot_on for n in mel_notes
        if any(m.index in vocal_bar_set and m.slot_start <= n.slot_on < m.slot_end for m in bp.measures)
    }

    slices = _build_chord_slices(bp)
    arranged: list[ScoreNote] = [copy.copy(n) for n in mel_notes]
    hybrid_fused_bars = 0

    for m in bp.measures:
        use_fusion = (
            bool(ta_list)
            and not global_disabled
            and (ta_sep_mode == "none" or (m.index in p_conf and p_conf[m.index].confident))
        )
        if use_fusion:
            arranged.extend(
                _fuse_measure_beta(
                    m, ta_list, mel_notes, active_onsets, target_topline, slices,
                    level, max_rh_n, max_rh_s, max_lh_n,
                )
            )
            hybrid_fused_bars += 1
        else:
            arranged.extend(
                _generate_measure_texture(m, mel_notes, slices, level, groove, max_rh_n, max_rh_s)
            )

    final_notes = sanitize_solo_notes(
        arranged, bp.measures, active_onsets, target_topline,
        bp.key_tonic, bp.key_mode,
        max_rh_notes=max_rh_n, max_rh_span=max_rh_s, max_lh_notes=max_lh_n, max_lh_span=max_lh_s,
    )

    if bp.vocal_notes and hybrid_fused_bars > 0:
        solo_source = "hybrid_fusion"
    elif bp.vocal_notes:
        solo_source = "track_b_vocal"
    else:
        solo_source = "track_a_topline"

    return SoloArrangeResult(
        notes=final_notes,
        solo_source=solo_source,
        bar_sources=mel_res.bar_sources,
        vocal_bars=vocal_bars,
        active_melody_onsets=active_onsets,
        effective_vocal_onsets=eff_vocal_onsets,
        target_topline=target_topline,
        lyric_coalesce_map=coalesce_map,
        coalesced_count=coalesced_count,
        hybrid_fused_bars=hybrid_fused_bars,
        low_end_signal_source=groove.signal_source,
        low_end_peak_slots=groove.peak_slots,
        raw_vocal_onsets=raw_vocal_onsets,
        coalesced_mel_notes=[copy.copy(n) for n in mel_notes],
    )
