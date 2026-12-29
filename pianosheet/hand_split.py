"""DP two-hand splitter with playability guards for Track A piano transcriptions."""
from __future__ import annotations

import math
from fractions import Fraction

from pianosheet.arrange import check_playability
from pianosheet.chords import spell_midi_in_key
from pianosheet.common import MeasureInfo, ScoreNote

MAX_NOTES_PER_HAND = 5
MAX_SPAN_PER_HAND = 12
BEAM_WIDTH = 8

_TUPLET_RATIO = (3, 2)
_TUPLET_METADATA = (
    "tuplet_beat_slot",
    "tuplet_sub_on",
    "tuplet_sub_dur",
    "tuplet_ratio",
)


def _hand_unary_cost(lh: list[ScoreNote], rh: list[ScoreNote]) -> float:
    cost = 0.0
    if len(lh) > MAX_NOTES_PER_HAND:
        cost += 1000.0 * (len(lh) - MAX_NOTES_PER_HAND)
    elif len(lh) > 4:
        cost += 8.0
    if len(rh) > MAX_NOTES_PER_HAND:
        cost += 1000.0 * (len(rh) - MAX_NOTES_PER_HAND)
    elif len(rh) > 4:
        cost += 8.0

    if lh:
        lh_span = lh[-1].midi - lh[0].midi
        if lh_span > MAX_SPAN_PER_HAND:
            cost += 500.0 + 40.0 * (lh_span - MAX_SPAN_PER_HAND)
        elif lh_span > 7:
            cost += 1.5 * (lh_span - 7)  # Prefer relaxed hand spans over unnecessary octave stretches
        if lh[-1].midi > 60:  # Above Middle C4: gentle push to keep upper notes in RH
            cost += 8.0 + 4.0 * (lh[-1].midi - 60)
        lh_center = sum(n.midi for n in lh) / len(lh)
        cost += 0.20 * abs(lh_center - 48.0)  # Gentle pull toward C3

    if rh:
        rh_span = rh[-1].midi - rh[0].midi
        if rh_span > MAX_SPAN_PER_HAND:
            cost += 500.0 + 40.0 * (rh_span - MAX_SPAN_PER_HAND)
        elif rh_span > 7:
            cost += 0.6 * (rh_span - 7)
        if rh[0].midi < 55:  # Below G3 uncomfortable for RH
            cost += 18.0 + 5.0 * (55 - rh[0].midi)
        rh_center = sum(n.midi for n in rh) / len(rh)
        cost += 0.20 * abs(rh_center - 69.0)  # Gentle pull toward A4

    return cost


def _center(notes: list[ScoreNote]) -> float | None:
    if not notes:
        return None
    return sum(n.midi for n in notes) / len(notes)


def _trim_hand_span_and_count(hand: list[ScoreNote]) -> tuple[list[ScoreNote], int]:
    """Ensure a single-onset hand group obeys count<=5 and span<=12."""
    dropped = 0
    if not hand:
        return hand, 0
    grp = sorted(hand, key=lambda n: n.midi)
    # Trim extreme span by dropping the weakest outer note
    while len(grp) >= 2 and grp[-1].midi - grp[0].midi > MAX_SPAN_PER_HAND:
        if grp[0].velocity <= grp[-1].velocity:
            grp.pop(0)
        else:
            grp.pop()
        dropped += 1
    # Trim count > 5 by dropping lowest-velocity inner note
    while len(grp) > MAX_NOTES_PER_HAND:
        inner = grp[1:-1] if len(grp) > 2 else grp
        weakest = min(inner, key=lambda n: (n.velocity, n.dur_slots, n.midi))
        grp.remove(weakest)
        dropped += 1
    return grp, dropped


def homophonize_per_hand(notes: list[ScoreNote]) -> tuple[list[ScoreNote], int]:
    """Align each hand (LH/RH) into a single clean non-overlapping voice.

    Simultaneous onsets in the same hand share one unified chord duration,
    capped at the next onset in that same hand. Eliminates multi-voice rest-soup
    and keeps cross-barline ties clean for MusicXML/MuseScore engraving.
    """
    modified = 0
    out: list[ScoreNote] = []
    for staff in ("LH", "RH"):
        by_onset: dict[int, list[ScoreNote]] = {}
        for nt in notes:
            if nt.staff == staff:
                by_onset.setdefault(nt.slot_on, []).append(nt)
        onsets = sorted(by_onset)
        for i, slot_on in enumerate(onsets):
            grp = by_onset[slot_on]
            next_on = onsets[i + 1] if i + 1 < len(onsets) else None
            target_off = max(n.slot_off for n in grp)
            if next_on is not None:
                target_off = min(target_off, next_on)
            target_off = max(slot_on + 1, target_off)
            for nt in grp:
                if nt.slot_off != target_off:
                    modified += 1
                    nt.slot_off = target_off
                out.append(nt)
    out.sort(key=lambda n: (n.slot_on, n.staff, n.midi))
    return out, modified


def allocate_two_voices_per_hand(
    notes: list[ScoreNote],
    measures: list[MeasureInfo] | None = None,
    enable_pedal_bridge: bool = True,
) -> tuple[list[ScoreNote], dict]:
    """Bridge CC64 pedal gaps and allocate up to 2 non-crossing voices per hand.

    Preserves sustained melody/harmony notes over moving inner lines (e.g. held
    B4+F#4 over 16th-note D#4->E4->D#4->C#4) while keeping at most 2 voices per
    staff and enforcing music21 10.5.2 cross-barline tie safety invariants.
    """
    modified = 0
    pedal_extended = 0
    barline_capped = 0
    out: list[ScoreNote] = []
    bar_ends = sorted({m.slot_end for m in measures}) if measures else []

    for staff in ("LH", "RH"):
        staff_notes = [nt for nt in notes if nt.staff == staff]

        # Tuplets are frozen and kept on one voice. Rolled groups are likewise
        # indivisible; Voice 1 is the deterministic default for these units.
        # Keeping them out of the ordinary onset algorithm prevents any of its
        # duration or voice changes from splitting such a unit.
        special: list[ScoreNote] = []
        regular: list[ScoreNote] = []
        tuplet_beats: dict[int | None, list[ScoreNote]] = {}
        rolled_groups: dict[int, list[ScoreNote]] = {}
        for nt in staff_notes:
            is_tuplet = nt.tuplet_ratio == _TUPLET_RATIO
            if is_tuplet:
                tuplet_beats.setdefault(nt.tuplet_beat_slot, []).append(nt)
            if nt.rolled_group_id is not None:
                rolled_groups.setdefault(nt.rolled_group_id, []).append(nt)
            if is_tuplet or nt.rolled_group_id is not None:
                special.append(nt)
            else:
                regular.append(nt)

        # A note can belong to both a tuplet beat and a rolled group. Assign the
        # complete connected special unit together so neither constraint is lost.
        special_voice: dict[int, int] = {}
        for beat_notes in tuplet_beats.values():
            for nt in beat_notes:
                special_voice[id(nt)] = 1
        for group in rolled_groups.values():
            group_voice = 1
            if group and any(special_voice.get(id(nt)) == 2 for nt in group):
                group_voice = 2
            for nt in group:
                special_voice[id(nt)] = group_voice
        for nt in special:
            nt.voice = special_voice.get(id(nt), 1)

        by_onset: dict[int, list[ScoreNote]] = {}
        for nt in regular:
            by_onset.setdefault(nt.slot_on, []).append(nt)
        onsets = sorted(by_onset)

        # Pass 1: CC64 pedal gap bridging (never extends past next_on purely from pedal)
        if enable_pedal_bridge:
            pedal_onsets = sorted({nt.slot_on for nt in staff_notes})
            for i, slot_on in enumerate(pedal_onsets):
                next_on = (
                    pedal_onsets[i + 1] if i + 1 < len(pedal_onsets) else None
                )
                for nt in staff_notes:
                    if nt.slot_on != slot_on or nt.tuplet_ratio == _TUPLET_RATIO:
                        continue
                    if nt.pedal_slot_off is not None and nt.pedal_slot_off > nt.slot_off:
                        if next_on is not None:
                            if nt.slot_off < next_on:
                                new_off = min(nt.pedal_slot_off, next_on)
                                if new_off > nt.slot_off:
                                    nt.slot_off = new_off
                                    pedal_extended += 1
                        else:
                            nt.slot_off = nt.pedal_slot_off
                            pedal_extended += 1

        # Pass 2: 2-voice assignment (voice in {1, 2})
        active: dict[int, list[ScoreNote]] = {1: [], 2: []}
        staff_out: list[ScoreNote] = list(special)

        def _can_coexist(held_notes: list[ScoreNote], new_notes: list[ScoreNote], held_voice: int) -> bool:
            held_m = [n.midi for n in held_notes]
            new_m = [n.midi for n in new_notes]
            if len(held_m) + len(new_m) > MAX_NOTES_PER_HAND:
                return False
            all_m = held_m + new_m
            if max(all_m) - min(all_m) > MAX_SPAN_PER_HAND:
                return False
            if set(held_m) & set(new_m):
                return False
            if held_voice == 1:
                return min(held_m) >= max(new_m)
            return max(held_m) <= min(new_m)

        def _trim_voice(vid: int, cut_slot: int) -> None:
            nonlocal modified
            for n in active[vid]:
                new_off = max(n.slot_on + 1, min(n.slot_off, cut_slot))
                if new_off != n.slot_off:
                    n.slot_off = new_off
                    modified += 1
            active[vid] = []

        for i, slot_on in enumerate(onsets):
            next_on = onsets[i + 1] if i + 1 < len(onsets) else None
            # Expire finished notes
            for vid in (1, 2):
                active[vid] = [n for n in active[vid] if n.slot_off > slot_on]

            grp = sorted(by_onset[slot_on], key=lambda n: n.midi)

            # Never allow a 3rd voice
            if active[1] and active[2]:
                grp_mean = sum(n.midi for n in grp) / len(grp)
                m1 = sum(n.midi for n in active[1]) / len(active[1])
                m2 = sum(n.midi for n in active[2]) / len(active[2])
                d1 = abs(m1 - grp_mean)
                d2 = abs(m2 - grp_mean)
                chosen_v = 2 if d2 <= d1 else 1
                _trim_voice(chosen_v, slot_on)

            if active[1] or active[2]:
                busy_v = 1 if active[1] else 2
                free_v = 2 if busy_v == 1 else 1
                if _can_coexist(active[busy_v], grp, busy_v):
                    target_off = max(n.slot_off for n in grp)
                    if next_on is not None and target_off > next_on:
                        if any(n.slot_off > next_on for n in active[busy_v]):
                            target_off = next_on
                    target_off = max(slot_on + 1, target_off)
                    for nt in grp:
                        if nt.slot_off != target_off:
                            modified += 1
                            nt.slot_off = target_off
                        nt.voice = free_v
                    active[free_v] = list(grp)
                    staff_out.extend(grp)
                    continue
                _trim_voice(busy_v, slot_on)

            # Both voices empty
            split_done = False
            if next_on is not None and len(grp) >= 2:
                sust = [n for n in grp if n.slot_off > next_on]
                short = [n for n in grp if n.slot_off <= next_on]
                if sust and short:
                    sust_lo, sust_hi = min(n.midi for n in sust), max(n.midi for n in sust)
                    short_lo, short_hi = min(n.midi for n in short), max(n.midi for n in short)
                    if sust_lo > short_hi or sust_hi < short_lo:
                        sust_off = max(slot_on + 1, max(n.slot_off for n in sust))
                        short_off = max(slot_on + 1, min(max(n.slot_off for n in short), next_on))
                        if sust_lo > short_hi:
                            hi_grp, hi_off = sust, sust_off
                            lo_grp, lo_off = short, short_off
                        else:
                            hi_grp, hi_off = short, short_off
                            lo_grp, lo_off = sust, sust_off
                        for nt in hi_grp:
                            if nt.slot_off != hi_off:
                                modified += 1
                                nt.slot_off = hi_off
                            nt.voice = 1
                        for nt in lo_grp:
                            if nt.slot_off != lo_off:
                                modified += 1
                                nt.slot_off = lo_off
                            nt.voice = 2
                        active[1] = list(hi_grp)
                        active[2] = list(lo_grp)
                        staff_out.extend(hi_grp)
                        staff_out.extend(lo_grp)
                        split_done = True

            if not split_done:
                target_off = max(slot_on + 1, max(n.slot_off for n in grp))
                chosen_v = 1
                if next_on is not None and target_off > next_on:
                    nxt_grp = by_onset[next_on]
                    if max(n.midi for n in grp) < min(n.midi for n in nxt_grp):
                        chosen_v = 2
                for nt in grp:
                    if nt.slot_off != target_off:
                        modified += 1
                        nt.slot_off = target_off
                    nt.voice = chosen_v
                active[chosen_v] = list(grp)
                staff_out.extend(grp)

        # Pass 3: Enforce music21 10.5.2 cross-barline tie safety invariant.
        # Frozen tuplets are excluded from clustering and are never capped.
        if special and staff_out:
            # Ensure rolled/special notes never collide with ordinary notes in the same voice:
            # 1) Unify slot_off within identical (voice, slot_on) clusters (non-tuplet only)
            # 2) Trim earlier non-tuplet clusters so no intra-voice overlap remains
            for vid in (1, 2):
                v_notes = [nt for nt in staff_out if nt.voice == vid]
                if not v_notes:
                    continue
                by_s: dict[int, list[ScoreNote]] = {}
                for nt in v_notes:
                    by_s.setdefault(nt.slot_on, []).append(nt)
                s_keys = sorted(by_s)
                for idx_s, s_on in enumerate(s_keys):
                    grp = by_s[s_on]
                    if all(nt.tuplet_ratio != _TUPLET_RATIO for nt in grp):
                        uni_off = max(s_on + 1, min(nt.slot_off for nt in grp))
                        for nt in grp:
                            if nt.slot_off != uni_off:
                                nt.slot_off = uni_off
                                modified += 1
                    if idx_s + 1 < len(s_keys):
                        nxt_on = s_keys[idx_s + 1]
                        for nt in grp:
                            if nt.tuplet_ratio != _TUPLET_RATIO and nt.slot_off > nxt_on:
                                nt.slot_off = max(nt.slot_on + 1, nxt_on)
                                modified += 1
            # 3) Enforce cross-barline tie safety across ALL staff_out (excluding frozen tuplets)
            if bar_ends:
                all_clusters: dict[tuple[int, int], list[ScoreNote]] = {}
                for nt in staff_out:
                    if nt.tuplet_ratio != _TUPLET_RATIO:
                        all_clusters.setdefault((nt.voice, nt.slot_on), []).append(nt)
                all_onsets = sorted({nt.slot_on for nt in staff_out})
                for b_end in bar_ends:
                    crossing = [
                        (v, s_on, grp)
                        for (v, s_on), grp in all_clusters.items()
                        if s_on < b_end < grp[0].slot_off
                    ]
                    if not crossing:
                        continue
                    to_cap: set[tuple[int, int]] = set()
                    for v, s_on, _grp in crossing:
                        if any(s_on < o < b_end for o in all_onsets):
                            to_cap.add((v, s_on))
                    rem = [(v, s_on, grp) for v, s_on, grp in crossing if (v, s_on) not in to_cap]
                    if len({v for v, _s, _g in rem}) > 1:
                        rem.sort(key=lambda item: (item[1], 1 if item[0] == 1 else 0), reverse=True)
                        for v, s_on, _grp in rem[1:]:
                            to_cap.add((v, s_on))
                    for key in to_cap:
                        for nt in all_clusters[key]:
                            if nt.slot_off > b_end:
                                nt.slot_off = max(nt.slot_on + 1, b_end)
                                barline_capped += 1
            # 4) Enforce per-staff simultaneous span & note-count limits against earlier sustained notes
            staff_onsets_all = sorted({nt.exact_start_ql for nt in staff_out})
            for t_ql in staff_onsets_all:
                sounding = [nt for nt in staff_out if nt.exact_start_ql <= t_ql < nt.exact_end_ql]
                if len(sounding) <= MAX_NOTES_PER_HAND and (
                    not sounding or max(n.midi for n in sounding) - min(n.midi for n in sounding) <= MAX_SPAN_PER_HAND
                ):
                    continue
                earlier = [nt for nt in sounding if nt.exact_start_ql < t_ql and nt.tuplet_ratio != _TUPLET_RATIO]
                for nt in earlier:
                    t_slot = int(round(float(t_ql) * 4))
                    nt.slot_off = max(nt.slot_on + 1, min(nt.slot_off, t_slot))
                    modified += 1
                # If still violating at t_ql, trim extreme non-rolled/lowest-priority notes at t_ql
                sounding = [nt for nt in staff_out if nt.exact_start_ql <= t_ql < nt.exact_end_ql]
                while len(sounding) > MAX_NOTES_PER_HAND:
                    drop_cand = min(sounding, key=lambda n: (1 if n.rolled_group_id is not None else 0, n.velocity, n.midi))
                    if drop_cand in staff_out:
                        staff_out.remove(drop_cand)
                    sounding.remove(drop_cand)
                    modified += 1
                while sounding and (max(n.midi for n in sounding) - min(n.midi for n in sounding) > MAX_SPAN_PER_HAND):
                    hi = max(sounding, key=lambda n: n.midi)
                    lo = min(sounding, key=lambda n: n.midi)
                    drop_cand = lo if (hi.rolled_group_id is not None and lo.rolled_group_id is None) else (
                        hi if (lo.rolled_group_id is not None and hi.rolled_group_id is None) else (
                            lo if lo.velocity < hi.velocity else hi
                        )
                    )
                    if drop_cand in staff_out:
                        staff_out.remove(drop_cand)
                    sounding.remove(drop_cand)
                    modified += 1
        elif bar_ends and staff_out:
            ordinary_out = [nt for nt in staff_out if nt not in special]
            clusters: dict[tuple[int, int], list[ScoreNote]] = {}
            for nt in ordinary_out:
                clusters.setdefault((nt.voice, nt.slot_on), []).append(nt)
            staff_onsets = sorted({nt.slot_on for nt in ordinary_out})

            for b_end in bar_ends:
                crossing = [
                    (v, s_on, grp)
                    for (v, s_on), grp in clusters.items()
                    if s_on < b_end < grp[0].slot_off
                ]
                if not crossing:
                    continue
                to_cap: set[tuple[int, int]] = set()
                # Condition 1: another onset in the same staff starts strictly between s_on and b_end
                for v, s_on, _grp in crossing:
                    if any(s_on < o < b_end for o in staff_onsets):
                        to_cap.add((v, s_on))
                # Condition 2: both voices still cross the exact same barline simultaneously
                rem = [(v, s_on, grp) for v, s_on, grp in crossing if (v, s_on) not in to_cap]
                if len({v for v, _s, _g in rem}) > 1:
                    # Keep the latest-starting (tie-break: Voice 1) crossing cluster
                    rem.sort(key=lambda item: (item[1], 1 if item[0] == 1 else 0), reverse=True)
                    for v, s_on, _grp in rem[1:]:
                        to_cap.add((v, s_on))
                for key in to_cap:
                    for nt in clusters[key]:
                        if nt.tuplet_ratio == _TUPLET_RATIO:
                            continue
                        if nt.slot_off > b_end:
                            nt.slot_off = max(nt.slot_on + 1, b_end)
                            barline_capped += 1

        out.extend(staff_out)

    out.sort(key=lambda n: (n.slot_on, n.staff, n.voice, n.midi))
    voice_stats = {
        "modified": modified,
        "pedal_extended": pedal_extended,
        "voice2_notes": sum(1 for n in out if n.voice == 2),
        "barline_capped": barline_capped,
    }
    return out, voice_stats


def _candidate_states(
    clusters: list[list[ScoreNote]],
) -> list[list[tuple[list[ScoreNote], list[ScoreNote], float, float | None, float | None]]]:
    states = []
    for cluster in clusters:
        cands = []
        for s in range(len(cluster) + 1):
            lh = cluster[:s]
            rh = cluster[s:]
            u = _hand_unary_cost(lh, rh)
            cands.append((lh, rh, u, _center(lh), _center(rh)))
        states.append(cands)
    return states


def _rolled_split_penalty(
    lh: list[ScoreNote],
    rh: list[ScoreNote],
    rolled_sizes: dict[int, int],
    rolled_spans: dict[int, int],
) -> float:
    lh_gids = {n.rolled_group_id for n in lh if n.rolled_group_id is not None}
    rh_gids = {n.rolled_group_id for n in rh if n.rolled_group_id is not None}
    penalty = 0.0
    for gid in lh_gids & rh_gids:
        if rolled_sizes.get(gid, 0) <= 5 and rolled_spans.get(gid, 0) <= 12:
            penalty += 10.0
    return penalty


def _sustained_penalties(
    held_lh: frozenset[tuple[int, Fraction]],
    held_rh: frozenset[tuple[int, Fraction]],
    lh_b: list[ScoreNote],
    rh_b: list[ScoreNote],
    rolled_sizes: dict[int, int],
    rolled_spans: dict[int, int],
) -> float:
    all_lh_m = {m for m, _ in held_lh} | {n.midi for n in lh_b}
    all_rh_m = {m for m, _ in held_rh} | {n.midi for n in rh_b}
    cost = 0.0

    if all_lh_m:
        span = max(all_lh_m) - min(all_lh_m)
        if span > 12:
            cost += 3.5 * (span - 12)
    if all_rh_m:
        span = max(all_rh_m) - min(all_rh_m)
        if span > 12:
            cost += 3.5 * (span - 12)

    if all_lh_m and all_rh_m and max(all_lh_m) >= min(all_rh_m):
        cost += 6.0 * (max(all_lh_m) - min(all_rh_m) + 1)

    if len(all_lh_m) > 5:
        cost += 4.0 * (len(all_lh_m) - 5)
    if len(all_rh_m) > 5:
        cost += 4.0 * (len(all_rh_m) - 5)

    cost += _rolled_split_penalty(lh_b, rh_b, rolled_sizes, rolled_spans)
    return cost


def _beam_search_states(
    clusters: list[list[ScoreNote]],
    states: list[list[tuple[list[ScoreNote], list[ScoreNote], float, float | None, float | None]]],
) -> list[int]:
    """Bounded-beam search over exact onsets and all still-sustained pitches."""
    if not clusters:
        return []

    rolled_sizes: dict[int, int] = {}
    rolled_pitches: dict[int, list[int]] = {}
    for cluster in clusters:
        for nt in cluster:
            gid = nt.rolled_group_id
            if gid is not None:
                rolled_sizes[gid] = rolled_sizes.get(gid, 0) + 1
                rolled_pitches.setdefault(gid, []).append(nt.midi)
    rolled_spans = {
        gid: max(pitches) - min(pitches)
        for gid, pitches in rolled_pitches.items()
    }

    # Beam entry: (cum_cost, cand_idx, active_lh, active_rh, parent_beam_idx)
    beams: list[tuple[float, int, frozenset[tuple[int, Fraction]], frozenset[tuple[int, Fraction]], int]] = []
    all_beams: list[list[tuple[float, int, frozenset[tuple[int, Fraction]], frozenset[tuple[int, Fraction]], int]]] = []

    first_states = states[0]
    distinct: dict[
        tuple[int, frozenset[tuple[int, Fraction]], frozenset[tuple[int, Fraction]]],
        tuple[float, int, frozenset[tuple[int, Fraction]], frozenset[tuple[int, Fraction]], int],
    ] = {}
    for ci, (lh_b, rh_b, u_b, _lc_b, _rc_b) in enumerate(first_states):
        active_lh = frozenset((n.midi, n.exact_end_ql) for n in lh_b)
        active_rh = frozenset((n.midi, n.exact_end_ql) for n in rh_b)
        key = (ci, active_lh, active_rh)
        entry = (u_b, ci, active_lh, active_rh, -1)
        if key not in distinct or u_b < distinct[key][0]:
            distinct[key] = entry
    beams = sorted(distinct.values(), key=lambda entry: entry[0])[:BEAM_WIDTH]
    all_beams.append(beams)

    for k in range(1, len(clusters)):
        cur_start_ql = clusters[k][0].exact_start_ql
        prev_states = states[k - 1]
        cur_states = states[k]
        next_distinct: dict[
            tuple[int, frozenset[tuple[int, Fraction]], frozenset[tuple[int, Fraction]]],
            tuple[float, int, frozenset[tuple[int, Fraction]], frozenset[tuple[int, Fraction]], int],
        ] = {}

        for parent_idx, beam in enumerate(beams):
            prev_cost, prev_ci, active_lh, active_rh, _parent = beam
            _lh_a, _rh_a, _u_a, lc_a, rc_a = prev_states[prev_ci]
            held_lh = frozenset(
                (m, e) for m, e in active_lh if e > cur_start_ql
            )
            held_rh = frozenset(
                (m, e) for m, e in active_rh if e > cur_start_ql
            )

            for ci, (lh_b, rh_b, u_b, lc_b, rc_b) in enumerate(cur_states):
                trans = 0.0
                if lc_a is not None and lc_b is not None:
                    trans += 0.6 * abs(lc_b - lc_a)
                if rc_a is not None and rc_b is not None:
                    trans += 0.6 * abs(rc_b - rc_a)

                cost = (
                    prev_cost
                    + u_b
                    + trans
                    + _sustained_penalties(
                        held_lh,
                        held_rh,
                        lh_b,
                        rh_b,
                        rolled_sizes,
                        rolled_spans,
                    )
                )
                new_active_lh = held_lh | {
                    (n.midi, n.exact_end_ql) for n in lh_b
                }
                new_active_rh = held_rh | {
                    (n.midi, n.exact_end_ql) for n in rh_b
                }
                new_active_lh = frozenset(new_active_lh)
                new_active_rh = frozenset(new_active_rh)
                key = (ci, new_active_lh, new_active_rh)
                entry = (cost, ci, new_active_lh, new_active_rh, parent_idx)
                if key not in next_distinct or cost < next_distinct[key][0]:
                    next_distinct[key] = entry

        beams = sorted(next_distinct.values(), key=lambda entry: entry[0])[:BEAM_WIDTH]
        all_beams.append(beams)

    beam_idx = min(range(len(beams)), key=lambda j: beams[j][0])
    chosen_idx = [0] * len(states)
    for k in range(len(states) - 1, -1, -1):
        entry = all_beams[k][beam_idx]
        chosen_idx[k] = entry[1]
        beam_idx = entry[4] if k > 0 else -1
    return chosen_idx


def _copy_score_note_for_staff(
    nt: ScoreNote,
    staff: str,
    key_tonic: str,
    key_mode: str,
) -> ScoreNote:
    sp = spell_midi_in_key(nt.midi, key_tonic, key_mode)
    return ScoreNote(
        nt.slot_on,
        nt.slot_off,
        nt.midi,
        staff=staff,
        velocity=nt.velocity,
        source="detected",
        spelling=sp,
        pedal_slot_off=nt.pedal_slot_off,
        arpeggiate=nt.arpeggiate,
        arpeggiate_dir=nt.arpeggiate_dir,
        rolled_group_id=nt.rolled_group_id,
        tuplet_beat_slot=nt.tuplet_beat_slot,
        tuplet_sub_on=nt.tuplet_sub_on,
        tuplet_sub_dur=nt.tuplet_sub_dur,
        tuplet_ratio=nt.tuplet_ratio,
    )


def _is_triplet(note: ScoreNote) -> bool:
    return note.tuplet_ratio == _TUPLET_RATIO


def _clear_triplet_metadata(note: ScoreNote) -> None:
    note.tuplet_ratio = None
    note.tuplet_beat_slot = None
    note.tuplet_sub_on = None
    note.tuplet_sub_dur = None


def _trim_note_to_slot(note: ScoreNote, new_off: int, trimmed_cross: int) -> tuple[int, bool]:
    """Trim a note, removing tuplet timing metadata whenever it is changed."""
    new_off = max(note.slot_on + 1, new_off)
    if new_off == note.slot_off:
        return trimmed_cross, False
    was_triplet = _is_triplet(note)
    note.slot_off = new_off
    if was_triplet:
        _clear_triplet_metadata(note)
    return trimmed_cross + 1, True


def split_hands_dp(
    notes: list[ScoreNote],
    key_tonic: str,
    key_mode: str,
    measures: list[MeasureInfo] | None = None,
    enable_sustained_memory: bool = False,
    enable_pedal_bridge: bool = True,
) -> tuple[list[ScoreNote], dict]:
    """Assign quantized piano ScoreNotes to LH/RH using DP continuity + playability guard."""
    if not notes:
        return [], {
            "lh_notes": 0,
            "rh_notes": 0,
            "dropped_guard": 0,
            "trimmed_cross": 0,
            "homophonized": 0,
            "pedal_extended": 0,
            "voice2_notes": 0,
            "barline_capped": 0,
        }

    if enable_sustained_memory:
        by_exact_onset: dict[Fraction, list[ScoreNote]] = {}
        for nt in notes:
            by_exact_onset.setdefault(nt.exact_start_ql, []).append(nt)
        exact_onsets = sorted(by_exact_onset)
        clusters = [
            sorted(by_exact_onset[onset], key=lambda n: n.midi)
            for onset in exact_onsets
        ]
    else:
        by_onset: dict[int, list[ScoreNote]] = {}
        for nt in notes:
            by_onset.setdefault(nt.slot_on, []).append(nt)
        onsets = sorted(by_onset)
        clusters = [
            sorted(by_onset[slot], key=lambda n: n.midi)
            for slot in onsets
        ]

    # Enumerate candidate splits per onset cluster
    states = _candidate_states(clusters)

    # DP forward pass (the original slot-based path remains unchanged).
    if not enable_sustained_memory:
        dp_costs: list[list[float]] = []
        backs: list[list[int]] = []
        dp_costs.append([c[2] for c in states[0]])
        backs.append([-1] * len(states[0]))

        for k in range(1, len(states)):
            prev = states[k - 1]
            cur = states[k]
            prev_dp = dp_costs[k - 1]
            new_dp: list[float] = []
            new_back: list[int] = []
            for _lh_b, _rh_b, u_b, lc_b, rc_b in cur:
                best_c = math.inf
                best_i = 0
                for i, (_lh_a, _rh_a, _u_a, lc_a, rc_a) in enumerate(prev):
                    trans = 0.0
                    if lc_a is not None and lc_b is not None:
                        trans += 0.6 * abs(lc_b - lc_a)
                    if rc_a is not None and rc_b is not None:
                        trans += 0.6 * abs(rc_b - rc_a)
                    c = prev_dp[i] + u_b + trans
                    if c < best_c:
                        best_c = c
                        best_i = i
                new_dp.append(best_c)
                new_back.append(best_i)
            dp_costs.append(new_dp)
            backs.append(new_back)

        # Backtrace
        idx = min(range(len(dp_costs[-1])), key=lambda j: dp_costs[-1][j])
        chosen_idx = [0] * len(states)
        for k in range(len(states) - 1, -1, -1):
            chosen_idx[k] = idx
            idx = backs[k][idx] if k > 0 else -1
    else:
        chosen_idx = _beam_search_states(clusters, states)

    # Materialize LH/RH notes with guardrails
    out: list[ScoreNote] = []
    dropped_guard = 0
    for k, ci in enumerate(chosen_idx):
        lh_raw, rh_raw, _u, _lc, _rc = states[k][ci]
        lh, d_l = _trim_hand_span_and_count(lh_raw)
        rh, d_r = _trim_hand_span_and_count(rh_raw)
        dropped_guard += d_l + d_r
        for nt in lh:
            out.append(_copy_score_note_for_staff(nt, "LH", key_tonic, key_mode))
        for nt in rh:
            out.append(_copy_score_note_for_staff(nt, "RH", key_tonic, key_mode))

    # Bridge CC64 pedal gaps and allocate up to 2 clean non-crossing voices per hand
    out, voice_stats = allocate_two_voices_per_hand(
        out,
        measures=measures,
        enable_pedal_bridge=enable_pedal_bridge,
    )

    # Resolve sustained cross-hand overlaps deterministically (trim earlier sustained chord)
    trimmed_cross = 0
    for _pass in range(8):
        rh_notes = [n for n in out if n.staff == "RH"]
        lh_notes = [n for n in out if n.staff == "LH"]
        changed = False
        to_remove: set[int] = set()

        def overlap(a: ScoreNote, b: ScoreNote) -> bool:
            if enable_sustained_memory:
                return (
                    b.exact_start_ql < a.exact_end_ql
                    and a.exact_start_ql < b.exact_end_ql
                )
            return b.slot_on < a.slot_off and a.slot_on < b.slot_off

        def onset(note: ScoreNote) -> int | Fraction:
            return note.exact_start_ql if enable_sustained_memory else note.slot_on

        def trim_peers(
            peers: list[ScoreNote],
            peer: ScoreNote,
            new_off: int | Fraction,
        ) -> None:
            nonlocal changed, trimmed_cross
            candidates = [
                n for n in peers
                if onset(n) == onset(peer)
                and n.voice == peer.voice
                and (
                    n.exact_end_ql > new_off
                    if enable_sustained_memory
                    else n.slot_off > new_off
                )
            ]
            # Non-tuplet notes are trimmed first; tuplet notes are only trimmed
            # when no ordinary note can absorb the overlap.
            candidates.sort(key=lambda n: (1 if _is_triplet(n) else 0, n.midi))
            for target in candidates:
                if enable_sustained_memory:
                    # A tuplet's exact end need not lie on the integer slot grid.
                    # Clearing its tuplet metadata makes its duration purely
                    # slot-based; use the nearest available slot boundary while
                    # preserving at least one slot of duration.
                    if _is_triplet(target):
                        boundary = target.slot_on + 1
                        if isinstance(new_off, Fraction):
                            probe = ScoreNote(
                                target.slot_on,
                                target.slot_off,
                                target.midi,
                                target.staff,
                                tuplet_ratio=None,
                            )
                            if probe.exact_start_ql < new_off:
                                boundary = max(
                                    boundary,
                                    min(target.slot_off, int(new_off) + 1),
                                )
                        target.slot_off = max(target.slot_on + 1, boundary)
                        _clear_triplet_metadata(target)
                        trimmed_cross += 1
                        changed = True
                        if target.slot_off <= target.slot_on:
                            to_remove.add(id(target))
                    else:
                        # Ordinary notes use the original slot-based trim. This
                        # also keeps their exact quarter-length endpoints aligned.
                        new_off_slot = target.slot_on + 1
                        if isinstance(new_off, Fraction):
                            # Infer the slot grid from an un-tupleted note when
                            # possible; otherwise a one-slot trim is the safe
                            # minimum that cannot extend the note.
                            new_off_slot = max(new_off_slot, min(target.slot_off, int(new_off) + 1))
                        trimmed_cross, did_change = _trim_note_to_slot(
                            target, new_off_slot, trimmed_cross
                        )
                        changed = changed or did_change
                        if target.slot_off <= target.slot_on:
                            to_remove.add(id(target))
                else:
                    trimmed_cross, did_change = _trim_note_to_slot(
                        target, int(new_off), trimmed_cross
                    )
                    changed = changed or did_change
                    if target.slot_off <= target.slot_on:
                        to_remove.add(id(target))

        for ln in lh_notes:
            for rn in rh_notes:
                if overlap(rn, ln) and rn.midi <= ln.midi:
                    if onset(ln) < onset(rn):
                        trim_peers(lh_notes, ln, onset(rn))
                    elif onset(rn) < onset(ln):
                        trim_peers(rh_notes, rn, onset(ln))
                    else:
                        # Same onset cross (rare after DP): prefer dropping a
                        # non-tuplet note and drop the weaker of the two otherwise.
                        if _is_triplet(ln) != _is_triplet(rn):
                            drop = rn if _is_triplet(ln) else ln
                        else:
                            drop = ln if ln.velocity <= rn.velocity else rn
                        to_remove.add(id(drop))
                        dropped_guard += 1
                        changed = True
        if to_remove:
            out = [n for n in out if id(n) not in to_remove]
        if not changed or not check_playability(out, max_lh_notes=MAX_NOTES_PER_HAND):
            break

    out = [n for n in out if n.slot_off > n.slot_on]
    out.sort(key=lambda n: (n.slot_on, n.staff, n.voice, n.midi))

    # Final rolled-group cleanup: an arpeggio mark is meaningful only for a
    # multi-note cluster. This also repairs metadata after any later trimming.
    rolled_clusters: dict[
        tuple[str, int, Fraction, Fraction, int],
        list[ScoreNote],
    ] = {}
    for nt in out:
        if nt.rolled_group_id is not None:
            key = (
                nt.staff,
                nt.voice,
                nt.exact_start_ql,
                nt.exact_end_ql,
                nt.rolled_group_id,
            )
            rolled_clusters.setdefault(key, []).append(nt)
    for cluster in rolled_clusters.values():
        if len(cluster) < 2:
            for nt in cluster:
                nt.arpeggiate = False
                nt.arpeggiate_dir = None

    stats = {
        "lh_notes": sum(1 for n in out if n.staff == "LH"),
        "rh_notes": sum(1 for n in out if n.staff == "RH"),
        "dropped_guard": dropped_guard,
        "trimmed_cross": trimmed_cross,
        "homophonized": voice_stats["modified"],
        "pedal_extended": voice_stats["pedal_extended"],
        "voice2_notes": voice_stats["voice2_notes"],
        "barline_capped": voice_stats["barline_capped"],
    }
    return out, stats
