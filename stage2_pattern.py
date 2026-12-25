"""§7 節奏音型域:slices → NoteEvent 序列(stab/arp)+ 譜小節裁剪。

自 stage2_arrange.py 純機械性拆分(行為零變動)。
stab/arp 的 LH 錨點政策見 render_events docstring(偏離説明:多和弦小節
LH 随和弦段移動,單和弦小節 = 「拍1発音持续至小節尾」特例)。
"""
from __future__ import annotations

from dataclasses import replace

from stage2_common import NoteEvent
from stage2_grid import Grid, Slice
from stage2_score import spell_midi


def render_events(slices: list[Slice], grid: Grid,
                  pattern: str) -> tuple[list[NoteEvent], list[dict]]:
    """slices → NoteEvent 序列(絕對 beat 網格)+ 記帳清单。

    stab(§7):LH 根音每段锚點発音(持续至下錨點/小節尾;單和弦小節即
      「拍 1 発音持续至小節尾」的 strictly 特例;多和弦小節 LH 随和弦
      移動——避免錯誤根音持续,見回報偏離説明);RH 段内每 beat 重新発音。
    arp(§7):LH 錨點 + 錨點+2 各発音一次(各 1 beat;超出小節/下段則不発,
      記帳);RH 八分音符上行分解(取 voicing 由低至高循环;段尾即和弦
      切換點 → 自然停在切換點)。
    段短於一拍(無覆盖 beat)→ RH 不発音(記帳 silent)。
    """
    events: list[NoteEvent] = []
    logs: list[dict] = []
    by_measure: dict[int, list[Slice]] = {}
    for sl in slices:
        by_measure.setdefault(sl.measure_index, []).append(sl)

    def spellings_of(sl: Slice) -> dict[int, tuple[str, int, int]]:
        """voicing midi → 拼法(pc → (semi,lstep) 唯一對映;省略音不在 voicing)。"""
        out: dict[int, tuple[str, int, int]] = {}
        if sl.parsed is None:
            return out
        pc_map = {(sl.parsed.root_pc + semi) % 12: (semi, ls)
                  for semi, ls in zip(sl.parsed.intervals, sl.parsed.letter_steps)}
        for midi in (sl.voicing_rh or ()):
            semi, ls = pc_map.get(midi % 12, (0, 0))
            out[midi] = spell_midi(sl.parsed.root_name, semi, ls, midi)
        for midi in sl.voicing_lh:
            out[midi] = spell_midi(sl.parsed.root_name, 0, 0, midi)
        return out

    for m in grid.measures:
        mslices = sorted(by_measure.get(m.index, []), key=lambda s: (s.anchor, s.beat0))
        for si, sl in enumerate(mslices):
            if sl.parsed is None or sl.voicing_rh is None:
                continue    # rest 政策(N/X 留白);hold 已代入 parsed
            nxt = (mslices[si + 1].anchor if si + 1 < len(mslices) else m.beat1)
            sp = spellings_of(sl)
            if pattern == "stab":
                dur_lh = nxt - sl.anchor
                if dur_lh > 0 and sl.voicing_lh:
                    events.append(NoteEvent("LH", float(sl.anchor), float(dur_lh),
                                            sl.voicing_lh[0], sp.get(sl.voicing_lh[0])))
                for j in range(sl.beat0, sl.beat1):
                    for midi in sl.voicing_rh:
                        events.append(NoteEvent("RH", float(j), 1.0, midi,
                                                sp.get(midi)))
            else:   # arp
                for a in (sl.anchor, sl.anchor + 2):
                    if not sl.voicing_lh:
                        break
                    if a < m.beat1 and a < nxt:
                        events.append(NoteEvent("LH", float(a), 1.0,
                                                sl.voicing_lh[0],
                                                sp.get(sl.voicing_lh[0])))
                    elif a == sl.anchor + 2 and sl.anchor + 2 < m.beat1:
                        logs.append({"measure": m.index, "symbol": sl.symbol,
                                     "kind": "arp_lh_clamped",
                                     "detail": "拍 3 落在下段内 → LH 只発拍 1"})
                rh = sl.voicing_rh
                k = 0
                for j in range(sl.beat0, sl.beat1):
                    for half in (0.0, 0.5):
                        events.append(NoteEvent("RH", j + half, 0.5, rh[k % len(rh)],
                                                sp.get(rh[k % len(rh)])))
                        k += 1
            if sl.beat0 == sl.beat1:
                logs.append({"measure": m.index, "symbol": sl.symbol,
                             "kind": "silent_slice",
                             "detail": "段短於一拍/無 beat → RH 不発音(§7)"})
    events.sort(key=lambda e: (e.onset, e.staff, e.midi))
    return events, logs


def clip_to_measures(events: list[NoteEvent], ts: int) -> list[NoteEvent]:
    """跨譜小節線的事件裁剪(記譜層:LH 持续音在线處分成兩音;不 ties,v1)。"""
    out: list[NoteEvent] = []
    for e in events:
        lo = int(e.onset // ts) * ts
        end_all = e.onset + e.dur
        while lo < end_all - 1e-9:
            o, end = max(e.onset, lo), min(end_all, lo + ts)
            if end - o > 1e-9:
                out.append(replace(e, onset=o, dur=end - o))
            lo += ts
    out.sort(key=lambda e: (e.onset, e.staff, e.midi))
    return out
