"""Chunk emission stitching, Semi-Markov stanza-jump DP, and monotonic note DP."""
from __future__ import annotations

import numpy as np

from pianosheet.common import MeasureInfo, ScoreNote


def _time_to_slot(t: float, measures: list[MeasureInfo]) -> int:
    """Piecewise linear map from real audio seconds to 16th-note score slot."""
    if not measures:
        return max(0, int(round(t * 8.0)))
    if t <= measures[0].start_s:
        m = measures[0]
        dur = max(1e-4, m.end_s - m.start_s)
        frac = (t - m.start_s) / dur
        return max(0, int(round(m.active_slot_start + frac * (m.active_slot_end - m.active_slot_start))))
    for m in measures:
        if t < m.end_s - 1e-9 or m is measures[-1]:
            dur = max(1e-4, m.end_s - m.start_s)
            frac = max(0.0, min(1.0, (t - m.start_s) / dur))
            pos = m.active_slot_start + frac * (m.active_slot_end - m.active_slot_start)
            return int(round(pos))
    return measures[-1].active_slot_end


def _slot_to_time(slot: int, measures: list[MeasureInfo]) -> float:
    """Piecewise linear inverse map from 16th-note score slot to real audio seconds."""
    if not measures:
        return max(0.0, slot / 8.0)
    if slot <= measures[0].slot_start:
        return float(measures[0].start_s)
    for m in measures:
        if slot <= m.slot_end or m is measures[-1]:
            active_span = max(1, m.active_slot_end - m.active_slot_start)
            frac = max(0.0, min(1.0, (slot - m.active_slot_start) / active_span))
            return float(m.start_s + frac * max(1e-4, m.end_s - m.start_s))
    return float(measures[-1].end_s)


def _find_measure_index(slot: int, measures: list[MeasureInfo]) -> int:
    """Return 0-based measure index containing `slot`."""
    if not measures:
        return 0
    if slot < measures[0].slot_start:
        return measures[0].index
    for m in measures:
        if m.slot_start <= slot < m.slot_end:
            return m.index
    return measures[-1].index


def stitch_chunk_emissions(chunks: list[np.ndarray], overlap_frames: int) -> np.ndarray:
    """Concatenate overlapping emission chunks by discarding `overlap_frames // 2` per inner edge."""
    if not chunks:
        return np.zeros((0, 0), dtype=np.float32)
    if len(chunks) == 1:
        return np.asarray(chunks[0])

    trim = max(0, int(overlap_frames) // 2)
    slices: list[np.ndarray] = []
    last_idx = len(chunks) - 1
    for i, chunk in enumerate(chunks):
        arr = np.asarray(chunk)
        start = 0 if i == 0 else min(trim, arr.shape[0])
        end = arr.shape[0] if i == last_idx else max(start, arr.shape[0] - trim)
        slices.append(arr[start:end])
    return np.concatenate(slices, axis=0)


def discover_stanzas_semi_markov(
    segment_scores: np.ndarray,
    n_stanzas: int,
    lrc_bonus: np.ndarray | None = None,
    section_bonus: np.ndarray | None = None,
    locked_spans: list[tuple[int, int, int]] | None = None,
) -> list[dict]:
    """Run Segment/Line-Level Semi-Markov DP over `[N_seg, n_stanzas]` scores.

    Supports multi-segment stanzas (`seg_end - seg_start >= 1`), backward repeat
    jumps (`is_auto_repeat=True`), `UNMATCHED / AD-LIB` absorption (`stanza_idx=None`),
    and exact `locked_spans` pinning `(seg_start, seg_end, stanza_idx)`.
    """
    scores = np.asarray(segment_scores, dtype=np.float64)
    if scores.ndim != 2:
        raise ValueError(f"segment_scores must be 2D [N_seg, n_stanzas], got shape {scores.shape}")
    if lrc_bonus is not None:
        scores = scores + np.asarray(lrc_bonus, dtype=np.float64)
    if section_bonus is not None:
        scores = scores + np.asarray(section_bonus, dtype=np.float64)

    n_seg, n_cols = scores.shape
    if n_seg == 0:
        return []
    k_count = min(int(n_stanzas), n_cols)
    if k_count <= 0:
        return [
            {
                "stanza_idx": None,
                "seg_start": 0,
                "seg_end": n_seg,
                "score": 0.0,
                "is_auto_repeat": False,
                "is_unmatched": True,
            }
        ]
    scores = scores[:, :k_count]

    # Calibrate unmatched threshold and transition penalties from score distribution
    row_max = np.max(scores, axis=1)
    fg = float(np.max(row_max))
    if k_count >= 2:
        sorted_rows = np.sort(scores, axis=1)
        bg = float(np.median(sorted_rows[:, :-1]))
    else:
        bg = float(np.min(scores)) - 1.0
    scale = max(1e-6, fg - bg)
    if k_count >= 2 and fg > bg + 1e-6:
        unmatched_thresh = bg + 0.30 * (fg - bg)
    else:
        unmatched_thresh = bg

    # Prefix sums of net emission above unmatched threshold
    net = scores - unmatched_thresh
    pref = np.zeros((n_seg + 1, k_count), dtype=np.float64)
    pref[1:] = np.cumsum(net, axis=0)

    # Index locked spans: (seg_start, seg_end, stanza_idx)
    locked_by_end: dict[int, tuple[int, int | None]] = {}
    locked_mask = [False] * n_seg
    if locked_spans:
        for a, b, st_idx in sorted(locked_spans):
            if not (0 <= a < b <= n_seg):
                raise ValueError(f"Invalid locked span {(a, b, st_idx)} for n_seg={n_seg}")
            if st_idx is not None and not (0 <= int(st_idx) < k_count):
                raise ValueError(f"Invalid locked stanza_idx {st_idx} for n_stanzas={k_count}")
            if any(locked_mask[i] for i in range(a, b)):
                raise ValueError(f"Overlapping locked span {(a, b, st_idx)}")
            for i in range(a, b):
                locked_mask[i] = True
            locked_by_end[b] = (a, None if st_idx is None else int(st_idx))

    # DP state index: 0..k_count-1 = last matched stanza, k_count = None (no matched stanza yet)
    none_state = k_count
    n_states = k_count + 1
    neg_inf = float("-inf")
    dp = np.full((n_seg + 1, n_states), neg_inf, dtype=np.float64)
    dp[0, none_state] = 0.0
    # Backpointer: (prev_t, prev_state, span_stanza_idx_or_None)
    back: list[list[tuple[int, int, int | None] | None]] = [
        [None] * n_states for _ in range(n_seg + 1)
    ]

    unmatched_entry_cost = 0.01 * scale
    forward_skip_unit = 0.15 * scale
    backward_repeat_cost = 0.25 * scale
    self_repeat_cost = 0.35 * scale

    def _trans_cost(prev_st: int, target_k: int) -> float:
        if prev_st == none_state:
            return 0.0 if target_k == 0 else forward_skip_unit * target_k
        if target_k == prev_st + 1:
            return 0.0
        if target_k > prev_st + 1:
            return forward_skip_unit * (target_k - prev_st)
        if target_k == prev_st:
            return self_repeat_cost
        return backward_repeat_cost

    for b in range(1, n_seg + 1):
        if b in locked_by_end:
            a, lk = locked_by_end[b]
            for prev_st in range(n_states):
                base = dp[a, prev_st]
                if base == neg_inf:
                    continue
                if lk is None:
                    cand = base - unmatched_entry_cost
                    nxt_st = prev_st
                else:
                    cand = base + (pref[b, lk] - pref[a, lk]) - _trans_cost(prev_st, lk)
                    nxt_st = lk
                if cand > dp[b, nxt_st]:
                    dp[b, nxt_st] = cand
                    back[b][nxt_st] = (a, prev_st, lk)
            continue

        if locked_mask[b - 1]:
            # Strictly inside a locked span; no free span may end at b
            continue

        for a in range(b - 1, -1, -1):
            if locked_mask[a]:
                break
            for prev_st in range(n_states):
                base = dp[a, prev_st]
                if base == neg_inf:
                    continue
                # UNMATCHED span [a, b)
                cand_u = base - unmatched_entry_cost
                if cand_u > dp[b, prev_st]:
                    dp[b, prev_st] = cand_u
                    back[b][prev_st] = (a, prev_st, None)

                # Matched stanza k over [a, b)
                span_vec = pref[b] - pref[a]
                for k in range(k_count):
                    cand = base + float(span_vec[k]) - _trans_cost(prev_st, k)
                    if cand > dp[b, k]:
                        dp[b, k] = cand
                        back[b][k] = (a, prev_st, k)

    best_st = int(np.argmax(dp[n_seg]))
    if dp[n_seg, best_st] == neg_inf:
        raise RuntimeError("Semi-Markov DP failed to find a valid path")

    raw_spans: list[tuple[int, int, int | None]] = []
    cur_t, cur_st = n_seg, best_st
    while cur_t > 0:
        bp = back[cur_t][cur_st]
        assert bp is not None
        prev_t, prev_st, span_k = bp
        raw_spans.append((prev_t, cur_t, span_k))
        cur_t, cur_st = prev_t, prev_st
    raw_spans.reverse()

    seen_stanzas: set[int] = set()
    result: list[dict] = []
    for a, b, span_k in raw_spans:
        if span_k is None:
            seg_score = float(np.mean(row_max[a:b]))
            result.append(
                {
                    "stanza_idx": None,
                    "seg_start": a,
                    "seg_end": b,
                    "score": round(seg_score, 6),
                    "is_auto_repeat": False,
                    "is_unmatched": True,
                }
            )
        else:
            is_repeat = span_k in seen_stanzas
            seen_stanzas.add(span_k)
            seg_score = float(np.mean(scores[a:b, span_k]))
            result.append(
                {
                    "stanza_idx": span_k,
                    "seg_start": a,
                    "seg_end": b,
                    "score": round(seg_score, 6),
                    "is_auto_repeat": is_repeat,
                    "is_unmatched": False,
                }
            )
    return result


def align_syllables_to_notes_dp(
    syllables: list[dict],
    vocal_notes: list[ScoreNote],
    measures: list[MeasureInfo],
) -> list[dict]:
    """Align acoustic syllables monotonically onto vocal ScoreNotes.

    Populates `measure_index`, `slot_on`, `wn_start`, `wn_end`, `extend: bool`,
    and lowers `confidence` on overflow syllables without cascading shifts.
    """
    if not syllables:
        return []

    notes = sorted(vocal_notes, key=lambda n: (n.slot_on, n.slot_off, -n.midi))
    if not notes:
        out_no_notes: list[dict] = []
        for syl in syllables:
            item = dict(syl)
            s_on = _time_to_slot(float(item.get("start_s", 0.0)), measures)
            s_off = max(s_on + 1, _time_to_slot(float(item.get("end_s", 0.0)), measures))
            item["measure_index"] = _find_measure_index(s_on, measures)
            item["slot_on"] = int(s_on)
            item["wn_start"] = round(s_on / 16.0, 6)
            item["wn_end"] = round(s_off / 16.0, 6)
            item["extend"] = False
            item["confidence"] = float(item.get("confidence", 1.0))
            out_no_notes.append(item)
        return out_no_notes

    m_cnt = len(syllables)
    n_cnt = len(notes)

    syl_times = [(float(s.get("start_s", 0.0)), float(s.get("end_s", 0.0))) for s in syllables]
    note_times = [(_slot_to_time(nt.slot_on, measures), _slot_to_time(nt.slot_off, measures)) for nt in notes]

    def _match_cost(i: int, j: int) -> float:
        ss, se = syl_times[i]
        ns, ne = note_times[j]
        onset_diff = abs(ss - ns)
        ov = max(0.0, min(se, ne) - max(ss, ns))
        denom = max(0.05, min(max(0.02, se - ss), max(0.02, ne - ns)))
        ov_ratio = min(1.0, ov / denom)
        dist_extra = 0.5 * max(0.0, onset_diff - 1.5)
        return onset_diff + dist_extra - 0.15 * ov_ratio

    def _is_melisma_note(syl_idx: int, note_idx: int) -> bool:
        ss, se = syl_times[syl_idx]
        ns, ne = note_times[note_idx]
        ndur = max(0.02, ne - ns)
        ov = max(0.0, min(se, ne) - max(ss, ns))
        return (ov >= 0.30 * ndur) or (ns >= ss - 0.05 and ns < se - 0.03)

    def _skip_note_cost(prev_syl_idx: int, note_idx: int) -> float:
        return 0.05 if _is_melisma_note(prev_syl_idx, note_idx) else 0.30

    def _overflow_cost(i: int, j: int) -> float:
        ss, _ = syl_times[i]
        ns, _ = note_times[j]
        return 0.55 + 0.50 * abs(ss - ns)

    inf = float("inf")
    dp_match = np.full((m_cnt, n_cnt), inf, dtype=np.float64)
    dp_over = np.full((m_cnt, n_cnt), inf, dtype=np.float64)
    # Backpointers: for dp_match[i, j] -> (prev_j, prev_was_over); for dp_over[i, j] -> prev_was_over
    bp_match = np.full((m_cnt, n_cnt, 2), -1, dtype=np.int32)
    bp_over = np.full((m_cnt, n_cnt), -1, dtype=np.int32)

    for j in range(n_cnt):
        dp_match[0, j] = _match_cost(0, j) + 0.15 * j
    dp_over[0, 0] = _overflow_cost(0, 0)

    for i in range(1, m_cnt):
        # Running O(N) minimum over p < j of min(dp_match[i-1, p], dp_over[i-1, p]) + skip_sum(p+1..j-1)
        run_cost = inf
        run_p = -1
        run_was_over = 0

        for j in range(n_cnt):
            # Overflow onto already-reached note j
            prev_m = dp_match[i - 1, j]
            prev_o = dp_over[i - 1, j]
            if prev_m <= prev_o:
                best_prev_j, best_over_flag = prev_m, 0
            else:
                best_prev_j, best_over_flag = prev_o, 1
            if best_prev_j < inf:
                dp_over[i, j] = best_prev_j + _overflow_cost(i, j)
                bp_over[i, j] = best_over_flag

            # Primary match on note j (from p < j)
            if j > 0 and run_cost < inf:
                dp_match[i, j] = run_cost + _match_cost(i, j)
                bp_match[i, j, 0] = run_p
                bp_match[i, j, 1] = run_was_over

            # Advance running minimum across note j for j' > j
            skip_j = _skip_note_cost(i - 1, j)
            adv_cost = run_cost + skip_j if run_cost < inf else inf
            if best_prev_j < adv_cost:
                run_cost = best_prev_j
                run_p = j
                run_was_over = best_over_flag
            else:
                run_cost = adv_cost

    # Backtrack from best ending state at i = m_cnt - 1
    best_last_cost = inf
    cur_j = 0
    cur_over = 0
    for j in range(n_cnt):
        if dp_match[m_cnt - 1, j] < best_last_cost:
            best_last_cost = dp_match[m_cnt - 1, j]
            cur_j = j
            cur_over = 0
        if dp_over[m_cnt - 1, j] < best_last_cost:
            best_last_cost = dp_over[m_cnt - 1, j]
            cur_j = j
            cur_over = 1

    assignments: list[tuple[int, bool]] = [(0, False)] * m_cnt
    for i in range(m_cnt - 1, -1, -1):
        assignments[i] = (cur_j, bool(cur_over))
        if i == 0:
            break
        if cur_over:
            cur_over = int(bp_over[i, cur_j])
        else:
            prev_j = int(bp_match[i, cur_j, 0])
            prev_over = int(bp_match[i, cur_j, 1])
            cur_j = prev_j
            cur_over = prev_over

    # Build aligned syllable dicts with melisma detection and overflow flagging
    aligned: list[dict] = []
    for i, syl in enumerate(syllables):
        item = dict(syl)
        note_j, is_over = assignments[i]
        base_note = notes[note_j]
        orig_conf = float(item.get("confidence", 1.0))

        if is_over:
            slot_on = int(base_note.slot_on)
            slot_off = int(base_note.slot_off)
            extend = False
            conf = round(min(orig_conf * 0.5, 0.45), 4)
        else:
            # Find next primary note index to bound melisma extension
            next_primary_j = n_cnt
            for k in range(i + 1, m_cnt):
                nj, n_over = assignments[k]
                if not n_over:
                    next_primary_j = nj
                    break

            last_j = note_j
            next_is_same_note_overflow = (
                i + 1 < m_cnt and assignments[i + 1][1] and assignments[i + 1][0] == note_j
            )
            if not next_is_same_note_overflow:
                for u in range(note_j + 1, next_primary_j):
                    if _is_melisma_note(i, u):
                        last_j = u
                    else:
                        break

            slot_on = int(base_note.slot_on)
            slot_off = int(notes[last_j].slot_off)
            extend = bool(last_j > note_j)
            conf = round(orig_conf, 4)

        item["measure_index"] = _find_measure_index(slot_on, measures)
        item["slot_on"] = slot_on
        item["wn_start"] = round(slot_on / 16.0, 6)
        item["wn_end"] = round(max(slot_on + 1, slot_off) / 16.0, 6)
        item["extend"] = extend
        item["confidence"] = conf
        aligned.append(item)

    return aligned


def build_cue_phrases(lines: list[dict], syllables: list[dict]) -> list[dict]:
    """Build beat-aligned line cue phrases from line records and aligned syllables."""
    syl_by_id: dict[str, dict] = {
        str(s["id"]): s for s in syllables if s.get("id") is not None
    }
    syls_by_line: dict[str, list[dict]] = {}
    for s in syllables:
        lid = s.get("line_id")
        if lid is not None:
            syls_by_line.setdefault(str(lid), []).append(s)

    cues: list[dict] = []
    for line in lines:
        line_id = str(line.get("id", ""))
        line_syls: list[dict] = []
        for sid in line.get("syllable_ids") or ():
            s_obj = syl_by_id.get(str(sid))
            if s_obj is not None:
                line_syls.append(s_obj)
        if not line_syls:
            line_syls = list(syls_by_line.get(line_id, ()))
        if not line_syls:
            continue

        first_syl = line_syls[0]
        start_s = min(float(s.get("start_s", 0.0)) for s in line_syls)
        end_s = max(float(s.get("end_s", start_s)) for s in line_syls)
        text = str(line.get("text") or "").strip()
        if not text:
            text = " ".join(str(s.get("text", "")) for s in line_syls).strip()
        cues.append(
            {
                "line_id": line_id,
                "measure_index": int(first_syl.get("measure_index", 0)),
                "slot_on": int(first_syl.get("slot_on", 0)),
                "start_s": round(start_s, 4),
                "end_s": round(max(start_s, end_s), 4),
                "text": text,
            }
        )
    return cues
