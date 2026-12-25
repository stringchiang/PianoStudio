"""DP two-hand splitter with playability guards for Track A piano transcriptions."""
from __future__ import annotations

import math

from pianosheet.arrange import check_playability
from pianosheet.chords import spell_midi_in_key
from pianosheet.common import MeasureInfo, ScoreNote

MAX_NOTES_PER_HAND = 5
MAX_SPAN_PER_HAND = 12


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
        by_onset: dict[int, list[ScoreNote]] = {}
        for nt in notes:
            if nt.staff == staff:
                by_onset.setdefault(nt.slot_on, []).append(nt)
        onsets = sorted(by_onset)

        # Pass 1: CC64 pedal gap bridging (never extends past next_on purely from pedal)
        for i, slot_on in enumerate(onsets):
            next_on = onsets[i + 1] if i + 1 < len(onsets) else None
            for nt in by_onset[slot_on]:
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
        staff_out: list[ScoreNote] = []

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

        # Pass 3: Enforce music21 10.5.2 cross-barline tie safety invariant
        if bar_ends and staff_out:
            clusters: dict[tuple[int, int], list[ScoreNote]] = {}
            for nt in staff_out:
                clusters.setdefault((nt.voice, nt.slot_on), []).append(nt)
            staff_onsets = sorted({nt.slot_on for nt in staff_out})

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


def split_hands_dp(
    notes: list[ScoreNote],
    key_tonic: str,
    key_mode: str,
    measures: list[MeasureInfo] | None = None,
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

    by_onset: dict[int, list[ScoreNote]] = {}
    for nt in notes:
        by_onset.setdefault(nt.slot_on, []).append(nt)
    onsets = sorted(by_onset)

    # Enumerate candidate splits per onset cluster
    states: list[list[tuple[list[ScoreNote], list[ScoreNote], float, float | None, float | None]]] = []
    for slot in onsets:
        cluster = sorted(by_onset[slot], key=lambda n: n.midi)
        cands = []
        for s in range(len(cluster) + 1):
            lh = cluster[:s]
            rh = cluster[s:]
            u = _hand_unary_cost(lh, rh)
            cands.append((lh, rh, u, _center(lh), _center(rh)))
        states.append(cands)

    # DP forward pass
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

    # Materialize LH/RH notes with guardrails
    out: list[ScoreNote] = []
    dropped_guard = 0
    for k, ci in enumerate(chosen_idx):
        lh_raw, rh_raw, _u, _lc, _rc = states[k][ci]
        lh, d_l = _trim_hand_span_and_count(lh_raw)
        rh, d_r = _trim_hand_span_and_count(rh_raw)
        dropped_guard += d_l + d_r
        for nt in lh:
            sp = spell_midi_in_key(nt.midi, key_tonic, key_mode)
            out.append(
                ScoreNote(
                    nt.slot_on, nt.slot_off, nt.midi, staff="LH",
                    velocity=nt.velocity, source="detected", spelling=sp,
                    pedal_slot_off=nt.pedal_slot_off,
                )
            )
        for nt in rh:
            sp = spell_midi_in_key(nt.midi, key_tonic, key_mode)
            out.append(
                ScoreNote(
                    nt.slot_on, nt.slot_off, nt.midi, staff="RH",
                    velocity=nt.velocity, source="detected", spelling=sp,
                    pedal_slot_off=nt.pedal_slot_off,
                )
            )

    # Bridge CC64 pedal gaps and allocate up to 2 clean non-crossing voices per hand
    out, voice_stats = allocate_two_voices_per_hand(out, measures=measures)

    # Resolve sustained cross-hand overlaps deterministically (trim earlier sustained chord)
    trimmed_cross = 0
    for _pass in range(8):
        rh_notes = [n for n in out if n.staff == "RH"]
        lh_notes = [n for n in out if n.staff == "LH"]
        changed = False
        to_remove: set[int] = set()
        for ln in lh_notes:
            for rn in rh_notes:
                if rn.slot_on < ln.slot_off and ln.slot_on < rn.slot_off and rn.midi <= ln.midi:
                    if ln.slot_on < rn.slot_on:
                        new_off = rn.slot_on
                        for peer in lh_notes:
                            if peer.slot_on == ln.slot_on and peer.voice == ln.voice and peer.slot_off > new_off:
                                peer.slot_off = new_off
                                trimmed_cross += 1
                                changed = True
                                if peer.slot_off <= peer.slot_on:
                                    to_remove.add(id(peer))
                    elif rn.slot_on < ln.slot_on:
                        new_off = ln.slot_on
                        for peer in rh_notes:
                            if peer.slot_on == rn.slot_on and peer.voice == rn.voice and peer.slot_off > new_off:
                                peer.slot_off = new_off
                                trimmed_cross += 1
                                changed = True
                                if peer.slot_off <= peer.slot_on:
                                    to_remove.add(id(peer))
                    else:
                        # Same onset cross (rare after DP): drop weaker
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
