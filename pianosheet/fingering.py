"""DP piano fingering engine (1-5) with 2-voice held-finger masking."""
from __future__ import annotations

import copy
import math

from pianosheet.common import ScoreNote

_BLACK_PCS = frozenset({1, 3, 6, 8, 10})

# Natural comfortable semitone span between finger pair (a, b) with a < b
_NATURAL_SPAN = {
    (1, 2): 2.0, (1, 3): 4.0, (1, 4): 5.5, (1, 5): 7.0,
    (2, 3): 2.0, (2, 4): 3.5, (2, 5): 5.5,
    (3, 4): 1.5, (3, 5): 3.5,
    (4, 5): 2.0,
}

_MAX_SPAN = {
    (1, 2): 5.0, (1, 3): 7.5, (1, 4): 9.5, (1, 5): 12.0,
    (2, 3): 4.5, (2, 4): 6.5, (2, 5): 9.0,
    (3, 4): 4.0, (3, 5): 6.5,
    (4, 5): 4.5,
}


def _is_black(midi: int) -> bool:
    return (midi % 12) in _BLACK_PCS


def _mirror_lh(fingers_rh: tuple[int, ...]) -> tuple[int, ...]:
    """Convert ascending RH finger tuple to ascending LH finger tuple."""
    return tuple(6 - f for f in fingers_rh)


def _chord_candidates(midis: list[int], staff: str) -> list[tuple[int, ...]]:
    """Return candidate ascending finger tuples (aligned with sorted midis)."""
    k = len(midis)
    if k == 1:
        return [(1,), (2,), (3,), (4,), (5,)]

    span = midis[-1] - midis[0]
    if k == 2:
        if span <= 4:
            rh_cands = [(1, 3), (2, 4), (1, 2), (3, 5), (2, 5), (1, 4)]
        elif span <= 7:
            rh_cands = [(1, 4), (1, 5), (1, 3), (2, 5)]
        else:
            rh_cands = [(1, 5), (1, 4)]
    elif k == 3:
        lo_gap = midis[1] - midis[0]
        hi_gap = midis[2] - midis[1]
        if span <= 4:
            rh_cands = [(1, 2, 3), (1, 2, 4), (1, 3, 5), (2, 3, 4)]
        elif hi_gap - lo_gap >= 2:
            rh_cands = [(1, 2, 5), (1, 2, 4), (1, 3, 5)]
        elif lo_gap - hi_gap >= 2:
            rh_cands = [(1, 3, 5), (1, 4, 5), (1, 2, 5)]
        else:
            rh_cands = [(1, 3, 5), (1, 2, 5), (1, 2, 4)]
    elif k == 4:
        rh_cands = [(1, 2, 3, 5), (1, 2, 4, 5)]
    else:
        rh_cands = [(1, 2, 3, 4, 5)]

    if staff == "LH":
        return [_mirror_lh(c) for c in rh_cands]
    return rh_cands


def _unary_cost(midis: list[int], fingers: tuple[int, ...], staff: str) -> float:
    cost = 0.0
    if len(midis) == 1:
        f = fingers[0]
        m = midis[0]
        # Gentle preference for stronger middle fingers on single notes
        cost += {1: 0.4, 2: 0.1, 3: 0.0, 4: 0.25, 5: 0.7}[f]
        if _is_black(m) and f in (1, 5):
            cost += 3.5 if f == 1 else 2.2
    else:
        for m, f in zip(midis, fingers):
            if _is_black(m) and f in (1, 5):
                cost += 1.5
    return cost


def _pair_step_cost(
    prev_m: int,
    prev_f: int,
    cur_m: int,
    cur_f: int,
    staff: str,
    gap_slots: int,
) -> float:
    """Transition cost between consecutive single notes within one hand."""
    # Phrase reset across rests >= 8 slots (half-bar)
    if gap_slots >= 8:
        return 0.0

    # Same pitch repeated
    if cur_m == prev_m:
        return 0.2 if cur_f == prev_f else 1.5

    # Normalize direction so "ascending" means moving away from pinky toward thumb?
    # Better: orient so positive dir_m = moving thumb -> pinky direction!
    # RH: higher midi -> higher finger (+1). LH: lower midi -> higher finger (+1).
    if staff == "RH":
        dm = cur_m - prev_m
        df = cur_f - prev_f
    else:
        dm = prev_m - cur_m
        df = cur_f - prev_f

    # Same finger on different pitches (discourage, allow on large leaps/gaps)
    if df == 0:
        return 4.0 + 0.5 * abs(dm)

    # Normal anatomical order: dm and df have the same sign
    if (dm > 0 and df > 0) or (dm < 0 and df < 0):
        lo_f, hi_f = (prev_f, cur_f) if prev_f < cur_f else (cur_f, prev_f)
        nat = _NATURAL_SPAN[(lo_f, hi_f)]
        mx = _MAX_SPAN[(lo_f, hi_f)]
        dist = abs(dm)
        cost = 0.8 * abs(dist - nat)
        if dist > mx:
            cost += 15.0 + 4.0 * (dist - mx)
        # Slightly discourage weak 4-5 stretch > 2 semitones
        if (lo_f, hi_f) == (4, 5) and dist > 2:
            cost += 1.2 * (dist - 2)
        return cost

    # Opposite sign: thumb-under / finger-over crossing
    dist = abs(dm)
    if dm > 0 and cur_f == 1 and prev_f in (2, 3, 4) and dist <= 2:
        # Classic thumb-under ascending (e.g. 3->1 on E->F)
        black_pen = 3.0 if _is_black(cur_m) else 0.0
        return 1.2 + black_pen
    if dm < 0 and prev_f == 1 and cur_f in (2, 3, 4) and dist <= 2:
        # Classic finger-over descending (e.g. 1->3 on F->E)
        black_pen = 3.0 if _is_black(prev_m) else 0.0
        return 1.2 + black_pen

    # Illegal/awkward crossing
    return 18.0 + 2.0 * dist


def _transition_cost(
    prev_midis: list[int],
    prev_fingers: tuple[int, ...],
    cur_midis: list[int],
    cur_fingers: tuple[int, ...],
    staff: str,
    gap_slots: int,
) -> float:
    if gap_slots >= 8:
        return 0.0
    if len(prev_midis) == 1 and len(cur_midis) == 1:
        return _pair_step_cost(prev_midis[0], prev_fingers[0], cur_midis[0], cur_fingers[0], staff, gap_slots)
    # Anchor chords using outer / mean voice distance
    c_lo = _pair_step_cost(prev_midis[0], prev_fingers[0], cur_midis[0], cur_fingers[0], staff, gap_slots)
    c_hi = _pair_step_cost(prev_midis[-1], prev_fingers[-1], cur_midis[-1], cur_fingers[-1], staff, gap_slots)
    return 0.5 * (c_lo + c_hi)


def _respects_held(
    midis: list[int],
    fingers: tuple[int, ...],
    held: list[tuple[int, int]],
    staff: str,
) -> bool:
    """Check candidate fingers do not collide with or cross currently held notes."""
    if not held:
        return True
    held_fingers = {f for _m, f in held}
    if any(f in held_fingers for f in fingers):
        return False
    for m, f in zip(midis, fingers):
        for hm, hf in held:
            if m < hm:
                if staff == "RH" and f >= hf:
                    return False
                if staff == "LH" and f <= hf:
                    return False
            elif m > hm:
                if staff == "RH" and f <= hf:
                    return False
                if staff == "LH" and f >= hf:
                    return False
    return True


def _assign_hand(hand_notes: list[ScoreNote], staff: str) -> None:
    """Assign 1..5 fingerings in-place to a single hand's ScoreNotes."""
    if not hand_notes:
        return

    by_onset: dict[int, list[ScoreNote]] = {}
    for nt in hand_notes:
        by_onset.setdefault(nt.slot_on, []).append(nt)
    onsets = sorted(by_onset)

    # Check if hand has ANY overlapping notes across voices (2-voice original texture)
    has_overlap = False
    max_end = -1
    for s_on in onsets:
        if s_on < max_end:
            has_overlap = True
            break
        max_end = max(max_end, max(n.slot_off for n in by_onset[s_on]))

    if not has_overlap:
        # Clean monophonic or chordal single-voice DP
        states: list[tuple[list[ScoreNote], list[int], list[tuple[int, ...]]]] = []
        for s_on in onsets:
            grp = sorted(by_onset[s_on], key=lambda n: n.midi)
            midis = [n.midi for n in grp]
            cands = _chord_candidates(midis, staff)
            states.append((grp, midis, cands))

        dp: list[list[float]] = []
        backs: list[list[int]] = []
        dp.append([_unary_cost(states[0][1], c, staff) for c in states[0][2]])
        backs.append([-1] * len(states[0][2]))

        for k in range(1, len(states)):
            prev_grp, prev_midis, prev_cands = states[k - 1]
            cur_grp, cur_midis, cur_cands = states[k]
            prev_end = max(n.slot_off for n in prev_grp)
            gap = max(0, cur_grp[0].slot_on - prev_end)
            new_dp: list[float] = []
            new_back: list[int] = []
            for cb in cur_cands:
                u = _unary_cost(cur_midis, cb, staff)
                best_c = math.inf
                best_i = 0
                for i, ca in enumerate(prev_cands):
                    c = dp[k - 1][i] + u + _transition_cost(prev_midis, ca, cur_midis, cb, staff, gap)
                    if c < best_c:
                        best_c = c
                        best_i = i
                new_dp.append(best_c)
                new_back.append(best_i)
            dp.append(new_dp)
            backs.append(new_back)

        idx = min(range(len(dp[-1])), key=lambda j: dp[-1][j])
        for k in range(len(states) - 1, -1, -1):
            grp, _midis, cands = states[k]
            chosen = cands[idx]
            for nt, f in zip(grp, chosen):
                nt.fingering = f
            idx = backs[k][idx] if k > 0 else -1
        return

    # Overlapping multi-voice hand: greedy forward assignment with active held-finger masking
    active: list[ScoreNote] = []
    prev_midis: list[int] | None = None
    prev_fingers: tuple[int, ...] | None = None
    prev_end = 0

    for s_on in onsets:
        active = [n for n in active if n.slot_off > s_on and n.fingering is not None]
        held = [(n.midi, n.fingering) for n in active]  # type: ignore[misc]
        grp = sorted(by_onset[s_on], key=lambda n: n.midi)
        # Deduplicate same-MIDI unisons across voices so they share one finger
        uniq_by_midi: dict[int, list[ScoreNote]] = {}
        for nt in grp:
            uniq_by_midi.setdefault(nt.midi, []).append(nt)
        midis = sorted(uniq_by_midi)

        # Build candidates obeying held-finger mask (fall back to unmasked if impossible)
        base_cands = _chord_candidates(midis, staff)
        if len(midis) > 1 and len(midis) <= 5 and not any(_respects_held(midis, c, held, staff) for c in base_cands):
            # Enumerate all strictly ordered tuples of length len(midis) from 1..5
            import itertools

            all_tups = list(itertools.combinations((1, 2, 3, 4, 5), len(midis)))
            if staff == "LH":
                all_tups = [tuple(reversed(t)) for t in all_tups]
            valid_cands = [c for c in all_tups if _respects_held(midis, c, held, staff)]
        else:
            valid_cands = [c for c in base_cands if _respects_held(midis, c, held, staff)]

        if not valid_cands:
            # Last-resort: pick unused fingers in anatomical order
            used = {f for _m, f in held}
            free = [f for f in (1, 2, 3, 4, 5) if f not in used]
            if len(free) >= len(midis):
                picked = free[: len(midis)] if staff == "RH" else list(reversed(free[-len(midis) :]))
                valid_cands = [tuple(picked)]
            else:
                valid_cands = base_cands[:1]

        gap = max(0, s_on - prev_end)
        best_cand = valid_cands[0]
        best_cost = math.inf
        for c in valid_cands:
            cost = _unary_cost(midis, c, staff)
            if prev_midis is not None and prev_fingers is not None:
                cost += _transition_cost(prev_midis, prev_fingers, midis, c, staff, gap)
            if cost < best_cost:
                best_cost = cost
                best_cand = c

        for idx_m, m in enumerate(midis):
            f_val = best_cand[idx_m] if idx_m < len(best_cand) else (5 if staff == "RH" else 1)
            for nt in uniq_by_midi[m]:
                nt.fingering = f_val
        active.extend(grp)
        prev_midis = midis
        prev_fingers = best_cand
        prev_end = max(n.slot_off for n in grp)


def assign_fingerings(notes: list[ScoreNote]) -> list[ScoreNote]:
    """Return copies of ScoreNotes with DP piano fingerings (1..5) for RH/LH."""
    out = [copy.copy(n) for n in notes]
    rh = [n for n in out if n.staff == "RH"]
    lh = [n for n in out if n.staff == "LH"]
    _assign_hand(rh, "RH")
    _assign_hand(lh, "LH")
    return out
