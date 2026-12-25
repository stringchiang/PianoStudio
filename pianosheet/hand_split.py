"""DP two-hand splitter with playability guards for Track A piano transcriptions."""
from __future__ import annotations

import math

from pianosheet.arrange import check_playability
from pianosheet.chords import spell_midi_in_key
from pianosheet.common import ScoreNote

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


def split_hands_dp(
    notes: list[ScoreNote],
    key_tonic: str,
    key_mode: str,
) -> tuple[list[ScoreNote], dict]:
    """Assign quantized piano ScoreNotes to LH/RH using DP continuity + playability guard."""
    if not notes:
        return [], {
            "lh_notes": 0,
            "rh_notes": 0,
            "dropped_guard": 0,
            "trimmed_cross": 0,
            "homophonized": 0,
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
                )
            )
        for nt in rh:
            sp = spell_midi_in_key(nt.midi, key_tonic, key_mode)
            out.append(
                ScoreNote(
                    nt.slot_on, nt.slot_off, nt.midi, staff="RH",
                    velocity=nt.velocity, source="detected", spelling=sp,
                )
            )

    # Homophonize each hand into a single clean non-overlapping voice
    out, homophonized = homophonize_per_hand(out)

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
                            if peer.slot_on == ln.slot_on and peer.slot_off > new_off:
                                peer.slot_off = new_off
                                trimmed_cross += 1
                                changed = True
                                if peer.slot_off <= peer.slot_on:
                                    to_remove.add(id(peer))
                    elif rn.slot_on < ln.slot_on:
                        new_off = ln.slot_on
                        for peer in rh_notes:
                            if peer.slot_on == rn.slot_on and peer.slot_off > new_off:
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

    out.sort(key=lambda n: (n.slot_on, n.staff, n.midi))
    stats = {
        "lh_notes": sum(1 for n in out if n.staff == "LH"),
        "rh_notes": sum(1 for n in out if n.staff == "RH"),
        "dropped_guard": dropped_guard,
        "trimmed_cross": trimmed_cross,
        "homophonized": homophonized,
    }
    return out, stats
