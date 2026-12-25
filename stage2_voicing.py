"""§6 voicing engine 域:候選生成 + voice-leading DP + 獨立約束檢查器。

自 stage2_arrange.py 純機械性拆分(行為零變動)。
先驗参数写死(§6:不得在評估集上扫参);檢查器獨立於生成器
(只吃 NoteEvent 序列,不共用实作——「測試有牙齒」文化)。
"""
from __future__ import annotations

import math

from stage2_chords import ParsedChord, apply_omission_policy, chord_tones
from stage2_common import ArrangeError, NoteEvent

# 先驗写死(§6:不得在 10 首上扫参):
#   LEAP_PENALTY=2/JUMP_THRESHOLD=7 —— 單聲部跳進 >7 半音(純五度)每条 +2。
#     依据:避免大跳主导 voicing 移動;與 stage1 HMM「平滑优先」同精神。
#     具体数値為先驗(未在評估集調過;stage1 §9 紀律延伸)。
LEAP_PENALTY = 2
JUMP_THRESHOLD = 7
RH_MIN_MIDI, RH_MAX_LOW = 60, 83     # RH 最低音 ∈ [C4, B5]
RH_MAX_SPAN = 12                     # span ≤ 八度(規格收紧;survey D.1)
RH_MAX_NOTES = 5                     # 每手 ≤5 音
LH_MIN_MIDI, LH_MAX_MIDI = 36, 47    # LH 根音 @ [C2, B2]
LH_MAX_NOTES = 2
LH_MAX_SPAN = 12


def generate_candidates(parsed: ParsedChord,
                        span_limit: int = RH_MAX_SPAN,
                        ) -> tuple[list[tuple[int, ...]], list[int]]:
    """RH 候選生成(§6):音程集合 → 所有满足約束的 voicing(確定性排序)。

    枚舉法:每音獨立選八度(k∈{5,6,7} → midi∈[60,95]),filt 最低音 ∈[60,83]
    且 span≤span_limit——完備覆盖所有合法 voicing(≤5 音、每音恰一次、
    無任意省略)。span_limit 僅供 self-test 突變對照放寬用,預設不得改。
    回傳 (候選 list, 被省略音 semi list)。
    """
    tones, dropped = apply_omission_policy(chord_tones(parsed))
    pcs = [t[2] for t in tones]
    n = len(pcs)
    cands: set[tuple[int, ...]] = set()

    def rec(i: int, acc: list[int]) -> None:
        if i == n:
            lo, hi = min(acc), max(acc)
            if RH_MIN_MIDI <= lo <= RH_MAX_LOW and hi - lo <= span_limit:
                cands.add(tuple(sorted(acc)))
            return
        for k in (5, 6, 7):
            acc.append(12 * k + pcs[i])
            rec(i + 1, acc)
            acc.pop()

    rec(0, [])
    if not cands:
        raise ArrangeError(f"{parsed.symbol}:候選生成為空(約束不可满足?)")
    return sorted(cands), dropped


def transition_cost(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    """转移代價(§6):排序後逐聲部配對 Σ|Δmidi| + 跳進 >7 每条 +2。

    長度不同 → 以 min(len) 配對,較長者的多余聲部不計代價(音不能省略,
    故多余聲部必然存在;此為确定性约定)。全程整數運算(deterministic)。
    """
    c = 0
    for x, y in zip(a, b):
        d = abs(x - y)
        c += d
        if d > JUMP_THRESHOLD:
            c += LEAP_PENALTY
    return c


def dp_voicings(cand_lists: list[list[tuple[int, ...]]]) -> list[tuple[int, ...]]:
    """voice-leading DP(整數成本、deterministic,§6;與 stage1 平滑同精神)。

    tie-break:成本相同 → 取 voicing 数値元組字典序较小者(先驅与当前層 alike)。
    首和弦無转移代價(全 0,由字典序 tie-break 定錨)。
    """
    if not cand_lists:
        return []
    best = [0] * len(cand_lists[0])
    backs: list[list[int]] = [[-1] * len(cand_lists[0])]
    for k in range(1, len(cand_lists)):
        prev, cur = cand_lists[k - 1], cand_lists[k]
        new_best = [math.inf] * len(cur)
        new_back = [-1] * len(cur)
        for j, cb in enumerate(cur):
            for i, ca in enumerate(prev):
                c = best[i] + transition_cost(ca, cb)
                if c < new_best[j] or (c == new_best[j] and new_back[j] >= 0
                                       and ca < prev[new_back[j]]):
                    new_best[j] = c
                    new_back[j] = i
        best, _ = new_best, new_back
        backs.append(new_back)
    j_best = min(range(len(best)), key=lambda j: (best[j], cand_lists[-1][j]))
    chosen: list[tuple[int, ...] | None] = [None] * len(cand_lists)
    k, j = len(cand_lists) - 1, j_best
    while k >= 0:
        chosen[k] = cand_lists[k][j]
        j = backs[k][j] if k > 0 else -1
        k -= 1
    return [c for c in chosen if c is not None]  # type: ignore[return-value]


def check_violations(events: list[NoteEvent]) -> list[dict]:
    """可彈性檢查器(§6;獨立於生成器——只吃 NoteEvent 序列,不共用实作)。

    檢查:每手音數(RH≤5/LH≤2)、span(RH/LH≤12)、不 cross hands
    (min(RH) > max(LH),逐重疊對)。任一違反 → 回傳明細(不静默修)。
    """
    viol: list[dict] = []
    groups: dict[tuple[str, float], list[int]] = {}
    for e in events:
        groups.setdefault((e.staff, e.onset), []).append(e.midi)
    for (staff, onset), midis in sorted(groups.items()):
        limit = RH_MAX_NOTES if staff == "RH" else LH_MAX_NOTES
        span_lim = RH_MAX_SPAN if staff == "RH" else LH_MAX_SPAN
        if len(midis) > limit:
            viol.append({"kind": f"{staff.lower()}_count", "onset_beat": onset,
                         "detail": f"{len(midis)} 音 > {limit}"})
        if max(midis) - min(midis) > span_lim:
            viol.append({"kind": f"{staff.lower()}_span", "onset_beat": onset,
                         "detail": f"span {max(midis) - min(midis)} > {span_lim}"})
    # cross hands:預先彙整 RH 群(onset → (min midi, max dur)),逐 LH 扫一遍
    rh_group: dict[float, tuple[int, float]] = {}
    for e in events:
        if e.staff == "RH":
            lo, dur = rh_group.get(e.onset, (e.midi, e.dur))
            rh_group[e.onset] = (min(lo, e.midi), max(dur, e.dur))
    rh_items = sorted(rh_group.items())
    for e in events:
        if e.staff != "LH":
            continue
        for onset, (rh_min, rh_dur) in rh_items:
            if onset < e.onset + e.dur and e.onset < onset + rh_dur:
                if rh_min <= e.midi:
                    viol.append({"kind": "cross_hands", "onset_beat": e.onset,
                                 "detail": f"LH {e.midi} ≥ min(RH) {rh_min} "
                                           f"(RH onset {onset})"})
                    break
    return viol
