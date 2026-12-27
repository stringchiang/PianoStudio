"""[G][Q] 節拍網格(reuse stage2_grid)與節奏量化(16 分網格;§6)。

網格 reuse(§6):`import stage2_grid` 優先(紅線是「不得修改」非「不得 import」);
stage2_grid 依赖(stage2_chords/stage2_common)皆純資料变换、無副作用 → 耦合干净、
走 import 路;`grid_source` 記 "import:stage2_grid.estimate_grid"(leadsheet.json)。
已知 grid 病況继承(Adele 倍速锁 136=67×2 等)如實沿用、不修 grid、proofread 標註。

量化規格(§6;解讀註記見下):
- subdivision 先驗 = 16 分音符網格;onset/offset 各吸到最近格點。
- 容差 = 半個 16 分(note 時值口徑):§6 原文「容差=半個 16 分(note 時值)」。
  端點最近吸附的偏差恒 ≤ 半格,故容差判定落在 **note 時值** 上:
  |snapped_dur − raw_dur| > 半格 → 「超容差」(仍 snap + 記帳;直方圖 mean/p95/max
  進 leadsheet.json、超容差明細進 proofread.md)。此為規格唯一可觸發的解讀、
  並使 §14.3「超容差 → snap+記帳」可檢(實作解讀、回報「偏離」節如實列出)。
- 極短 note(<1/16):同音高相鄰者合併、否則剔除較短者 + 記帳。
- 跨小節線:切割 + 記帳(切割點清单進 leadsheet.json)。
- 單聲部守恆:重疊 note 截斷前音、同/包含位置留強者(譜是單 Voice 旋律線,§8.1;
  設計稿未明列之實作必要,記帳 leadsheet.json、回報「偏離」節如實列出)。

确定性:全部排序鍵含確定性 tie-break(輸入列索引);無隨機/時間/記憶體位址依赖。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import stage2_grid  # §6 reuse(唯讀 import、零修改 stage2 檔)
from stage2_grid import Grid

from stage3_common import DUR_TOL_SLOTS, LeadSheetError, QuantNote, RawNote

GRID_SOURCE = "import:stage2_grid.estimate_grid"
SLOTS_PER_BEAT = 4          # 16 分網格:1 beat(四分)= 4 slot(§6 先驗写死)


@dataclass
class QuantGrid:
    """量化網格:origin t0 = 首 downbeat;slot = 16 分音符(§6)。"""
    t0: float
    slot_dur: float                 # 一個 16 分的秒長 = 60/bpm/4
    ts: int                         # 拍號分子(beat = 四分音符)
    bpm: float
    grid: Grid                      # stage2_grid 輸入小節構造(downbeat 邊界)

    @property
    def slots_per_measure(self) -> int:
        return SLOTS_PER_BEAT * self.ts

    def slot_time(self, slot: int) -> float:
        return self.t0 + slot * self.slot_dur


@dataclass
class SplitFragment:
    """跨小節線切割後的譜面片段(§6;note_idx 指回 QuantNote)。"""
    note_idx: int
    slot_on: int
    slot_off: int
    midi: int

    @property
    def dur_slots(self) -> int:
        return self.slot_off - self.slot_on


@dataclass
class QuantResult:
    notes: list[QuantNote] = field(default_factory=list)          # 最終音樂音符(未切割)
    fragments: list[SplitFragment] = field(default_factory=list)  # 譜面片段(切割後)
    stats: dict = field(default_factory=dict)
    merges: list[dict] = field(default_factory=list)
    drops: list[dict] = field(default_factory=list)
    truncations: list[dict] = field(default_factory=list)
    replacements: list[dict] = field(default_factory=list)
    pre_grid_drops: list[dict] = field(default_factory=list)
    clamps: list[dict] = field(default_factory=list)
    splits: list[dict] = field(default_factory=list)
    over_tolerance: list[dict] = field(default_factory=list)


def build_quant_grid(beats: list[float], downbeats: list[float],
                     song_end_s: float) -> tuple[Grid, QuantGrid]:
    """[G] 網格:reuse stage2_grid.estimate_grid(§6 規格原样)+ QuantGrid 裝配。"""
    grid = stage2_grid.estimate_grid(beats, downbeats, song_end_s)
    t0 = float(downbeats[0])
    slot_dur = 60.0 / grid.bpm / SLOTS_PER_BEAT    # 16 分 = 60/bpm/4 秒
    qg = QuantGrid(t0=t0, slot_dur=slot_dur, ts=grid.ts, bpm=grid.bpm, grid=grid)
    return grid, qg


def _work_key(w: dict) -> tuple:
    """确定性排序鍵:位置 → 音高 → 輸入列索引(tie-break)。"""
    return (w["slot_on"], w["slot_off"], w["midi"], w["idx"])


def quantize_notes(notes: list[RawNote], qg: QuantGrid) -> QuantResult:
    """[Q] 16 分量化全鏈:snap → 極短合併/剔除 → 單聲部重疊守恆 → 超容差 → 跨線切割。"""
    res = QuantResult()
    slot = qg.slot_dur

    # -- 1) snap + 網格前剔除/clamp ------------------------------------------------
    work: list[dict] = []
    for i, rn in enumerate(notes):
        raw_on = (rn.start_s - qg.t0) / slot
        raw_off = (rn.end_s - qg.t0) / slot
        s_on, s_off = int(round(raw_on)), int(round(raw_off))
        if s_off < 0:
            res.pre_grid_drops.append(
                {"idx": i, "start_s": rn.start_s, "end_s": rn.end_s,
                 "pitch_midi": rn.pitch_midi,
                 "reason": "整段早於網格 origin(首 downbeat)→ 剔除(§6 記帳)"})
            continue
        if s_on < 0:
            res.clamps.append({"idx": i, "pitch_midi": rn.pitch_midi,
                               "raw_slot_on": round(raw_on, 3),
                               "reason": "onset 早於網格 origin → clamp 至 slot 0(§6 記帳)"})
            s_on = 0
        work.append({"raw_on": raw_on, "raw_off": raw_off, "slot_on": s_on,
                     "slot_off": s_off, "midi": rn.pitch_midi,
                     "amplitude": rn.amplitude, "confidence": rn.confidence,
                     "n_raw": 1, "idx": i})

    # -- 2) 極短 note:同音高相鄰合併、否則剔除較短者(§6)--------------------------
    work.sort(key=_work_key)
    guard = 0
    while True:
        guard += 1
        if guard > 4 * (len(work) + 2):
            raise LeadSheetError("極短 note 合併迴圈未收斂——邏輯异常")
        target = next((j for j, w in enumerate(work)
                       if w["slot_off"] - w["slot_on"] < 1), None)
        if target is None:
            break
        w = work[target]
        partner = None
        if target > 0 and work[target - 1]["midi"] == w["midi"] \
                and work[target - 1]["slot_off"] == w["slot_on"]:
            partner = target - 1                       # 前鄰優先(确定性)
        elif target + 1 < len(work) and work[target + 1]["midi"] == w["midi"] \
                and work[target + 1]["slot_on"] == w["slot_off"]:
            partner = target + 1
        if partner is not None:
            p = work[partner]
            merged = {"raw_on": min(p["raw_on"], w["raw_on"]),
                      "raw_off": max(p["raw_off"], w["raw_off"]),
                      "slot_on": min(p["slot_on"], w["slot_on"]),
                      "slot_off": max(p["slot_off"], w["slot_off"]),
                      "midi": w["midi"],
                      "amplitude": max(p["amplitude"], w["amplitude"]),
                      "confidence": max(p["confidence"], w["confidence"]),
                      "n_raw": p["n_raw"] + w["n_raw"],
                      "idx": min(p["idx"], w["idx"])}
            res.merges.append({"kept_idx": merged["idx"],
                               "merged_away_idx": max(p["idx"], w["idx"]),
                               "span_slots": [merged["slot_on"], merged["slot_off"]],
                               "midi": w["midi"], "n_raw": merged["n_raw"]})
            lo, hi = min(target, partner), max(target, partner)
            work[lo:hi + 1] = [merged]
            work.sort(key=_work_key)
        else:
            res.drops.append({"idx": w["idx"],
                              "span_slots": [w["slot_on"], w["slot_off"]],
                              "midi": w["midi"],
                              "reason": "極短 note(<1/16)無同音高相鄰可合併 → 剔除較短者(§6)"})
            work.pop(target)

    # -- 3) 單聲部重疊守恆(截斷前音;同/包含位置留強者)-----------------------------
    work.sort(key=_work_key)
    kept: list[dict] = []
    for w in work:
        dropped = False
        while kept and kept[-1]["slot_off"] > w["slot_on"]:
            last = kept[-1]
            if last["slot_on"] == w["slot_on"] or last["slot_off"] >= w["slot_off"]:
                # 同 onset 或 w 被 last 包住:留強者(amplitude 大;tie → 低音)
                if (w["amplitude"] > last["amplitude"]
                        or (w["amplitude"] == last["amplitude"] and w["midi"] < last["midi"])):
                    res.replacements.append({"dropped_idx": last["idx"],
                                             "kept_idx": w["idx"], "midi": w["midi"],
                                             "reason": "同/包含位置:較強 note 取代被包住者(單聲部)"})
                    kept.pop()
                else:
                    res.replacements.append({"dropped_idx": w["idx"],
                                             "kept_idx": last["idx"], "midi": last["midi"],
                                             "reason": "同/包含位置且較弱 → 剔除(單聲部)"})
                    dropped = True
                break
            # w 延伸超過 last → 截斷 last 至 w.onset
            old_off = last["slot_off"]
            last["slot_off"] = w["slot_on"]
            res.truncations.append({"idx": last["idx"], "midi": last["midi"],
                                    "was_slot_off": old_off, "now_slot_off": w["slot_on"],
                                    "lost_slots": old_off - w["slot_on"],
                                    "reason": "重疊截斷(單聲部旋律線;§8.1)"})
            if last["slot_off"] - last["slot_on"] < 1:
                res.drops.append({"idx": last["idx"],
                                  "span_slots": [last["slot_on"], last["slot_off"]],
                                  "midi": last["midi"],
                                  "reason": "重疊截斷後極短(<1/16)→ 剔除(§6 記帳)"})
                kept.pop()
            break
        if not dropped:
            kept.append(w)

    # -- 4) QuantNote 裝配 + 超容差判定 + 偏差直方圖 --------------------------------
    kept.sort(key=_work_key)
    endpoint_devs: list[float] = []
    for w in kept:
        # 端點偏差(union span 口徑):構成原始端點不保留(合併 note 如實以 union 計)
        dev_on = abs(w["raw_on"] - w["slot_on"])
        dev_off = abs(w["raw_off"] - w["slot_off"])
        qn = QuantNote(slot_on=w["slot_on"], slot_off=w["slot_off"], midi=w["midi"],
                       amplitude=w["amplitude"], confidence=w["confidence"],
                       devs=[(dev_on, dev_off)], n_raw=w["n_raw"])
        qn.dev_s = round(max(dev_on, dev_off) * slot, 4)
        endpoint_devs.extend([dev_on, dev_off])
        # 超容差(§6 解讀註記見模塊 docstring):時值誤差 > 半格
        raw_dur = w["raw_off"] - w["raw_on"]
        dev_dur = abs(qn.dur_slots - raw_dur)
        if dev_dur > DUR_TOL_SLOTS + 1e-9:
            res.over_tolerance.append({
                "idx": w["idx"], "midi": w["midi"],
                "raw_dur_slots": round(raw_dur, 3),
                "snapped_dur_slots": qn.dur_slots,
                "dev_slots": round(dev_dur, 3)})
        res.notes.append(qn)

    if endpoint_devs:
        arr = sorted(endpoint_devs)
        n = len(arr)
        p95 = arr[min(n - 1, int(round(0.95 * (n - 1))))]
        res.stats["endpoint_deviations_slots"] = {
            "n_endpoints": 2 * n,
            "mean": round(sum(arr) / n, 4), "p95": round(p95, 4),
            "max": round(arr[-1], 4)}
    else:
        res.stats["endpoint_deviations_slots"] = {"n_endpoints": 0, "mean": 0.0,
                                                  "p95": 0.0, "max": 0.0}
    res.stats["slot_dur_s"] = round(slot, 6)
    res.stats["grid_origin_s"] = round(qg.t0, 4)
    res.stats["n_over_tolerance"] = len(res.over_tolerance)

    # -- 5) 跨小節線切割(§6;時長守恆由 pipeline violations 覆核)------------------
    spm = qg.slots_per_measure
    for ni, qn in enumerate(res.notes):
        bounds = [k * spm for k in range(qn.slot_on // spm + 1, qn.slot_off // spm + 1)
                  if qn.slot_on < k * spm < qn.slot_off]
        if not bounds:
            res.fragments.append(SplitFragment(ni, qn.slot_on, qn.slot_off, qn.midi))
            continue
        prev = qn.slot_on
        for b in bounds:
            res.fragments.append(SplitFragment(ni, prev, b, qn.midi))
            res.splits.append({"note_idx": ni, "at_slot": b,
                               "at_s": round(qg.slot_time(b), 4),
                               "measure": b // spm + 1})
            prev = b
        res.fragments.append(SplitFragment(ni, prev, qn.slot_off, qn.midi))

    return res