"""[E] 旋律抽取域:Basic Pitch(P0/P1 參數組)+ 后處理假陽性過濾(§5)。

實據(spike 批次 A):
- `predict(audio, model_or_model_path=model, ...)` → 3-tuple
  `(model_output dict, PrettyMIDI, note_events)`;note_events 元素 =
  `(start_s, end_s, pitch_midi, amplitude, pitch_bends)` 元組——**直接用 [2]、
  不需经 PrettyMIDI 中盤**(spike「對實作的含義」)。
- 無獨立 velocity → velocity = round(127 × amplitude)(derived,§5.4)。
- 模型隨套件自帶(ICASSP_2022、無下載);載入 ~1s、**可跨 call 共用**
  → 模塊級 lazy singleton(管線形态:載入一次、每首 call predict)。
- 参數組 P0/P1 = §5.2 先註冊候選;選定 P1(寫死為預設,BP_CHOSEN_SET)。
"""
from __future__ import annotations

from pathlib import Path

from stage3_common import (BP_PARAM_SETS, SHORT_INTERVAL_ST, SHORT_NOTE_MS,
                           VOCAB_FREQ_HIGH, VOCAB_FREQ_LOW, LeadSheetError,
                           RawNote)

_BP_MODEL = None    # 進程級 singleton(跨歌曲共用;spike:載入 1.0s)


def get_bp_model():
    """載入(或取回快取)Basic Pitch ICASSP_2022 模型;進程內共用。"""
    global _BP_MODEL
    if _BP_MODEL is None:
        from basic_pitch.inference import ICASSP_2022_MODEL_PATH, Model
        _BP_MODEL = Model(ICASSP_2022_MODEL_PATH)
    return _BP_MODEL


def extract_raw_notes(vocals_path: Path, param_set: str) -> list[RawNote]:
    """Basic Pitch 推理 → RawNote 列Express表(未后處理;§5.4)。

    param_set:"P0"(套件預設,provenance 用)/ "P1"(選定組、預設)。
    """
    if param_set not in BP_PARAM_SETS:
        raise LeadSheetError(f"未知 BP 參數組:{param_set!r}(可选 {sorted(BP_PARAM_SETS)})")
    if not vocals_path.is_file():
        raise LeadSheetError(f"vocals 音檔不存在:{vocals_path}")
    from basic_pitch.inference import predict  # 延遲 import(self-test 不跑 BP)

    params = BP_PARAM_SETS[param_set]
    model = get_bp_model()
    _out, _midi, note_events = predict(
        str(vocals_path), model_or_model_path=model,
        onset_threshold=params["onset_threshold"],
        frame_threshold=params["frame_threshold"],
        minimum_note_length=params["minimum_note_length"],
        minimum_frequency=params["minimum_frequency"],
        maximum_frequency=params["maximum_frequency"])
    notes: list[RawNote] = []
    for ev in note_events:
        start_s, end_s, pitch_midi, amplitude = float(ev[0]), float(ev[1]), int(ev[2]), float(ev[3])
        if end_s <= start_s:
            continue    # 零時長事件:源頭滤除(記帳於 postprocess.raw_skipped)
        notes.append(RawNote(start_s, end_s, pitch_midi, amplitude))
    notes.sort(key=lambda n: (n.start_s, n.end_s, n.pitch_midi))
    return notes


def postprocess_filter(notes: list[RawNote]) -> tuple[list[RawNote], int]:
    """§5.3 假陽性過濾:相鄰兩 note 皆 <80ms 且音程 >12 半音 → 剔除較短者。

    「相鄰」= 时间排序後相鄰對(重疊與否皆算);剔除較短者(同長 → 剔後者、
    确定性);單遍扫描(過濾後不重扫——先驗写死、不做迭代收斂)。
    回傳 (保留列, 剔除數)。
    """
    n = len(notes)
    dropped: set[int] = set()
    i = 0
    while i + 1 < n:
        a, b = notes[i], notes[i + 1]
        dur_a = a.end_s - a.start_s
        dur_b = b.end_s - b.start_s
        if (dur_a * 1000 < SHORT_NOTE_MS and dur_b * 1000 < SHORT_NOTE_MS
                and abs(a.pitch_midi - b.pitch_midi) > SHORT_INTERVAL_ST):
            drop_idx = i if dur_a < dur_b else i + 1
            dropped.add(drop_idx)
            i += 2  # True single-pass: do not re-scan newly adjacent pair
        else:
            i += 1
    kept = [nt for idx, nt in enumerate(notes) if idx not in dropped]
    return kept, len(dropped)


def observed_metrics(notes: list[RawNote]) -> dict:
    """本 run 觀測指標(§5.2 先註冊口徑;記帳 melody.json、不用于選參)。"""
    n = len(notes)
    if n == 0:
        return {"n_notes": 0, "out_of_range": 0, "out_of_range_rate": 0.0,
                "total_dur_s": 0.0, "pitch_min": None, "pitch_max": None}
    oor = sum(1 for x in notes
              if x.pitch_midi < VOCAB_FREQ_LOW or x.pitch_midi > VOCAB_FREQ_HIGH)
    total_dur = sum(x.end_s - x.start_s for x in notes)
    return {"n_notes": n, "out_of_range": oor,
            "out_of_range_rate": round(oor / n, 4),
            "total_dur_s": round(total_dur, 2),
            "pitch_min": min(x.pitch_midi for x in notes),
            "pitch_max": max(x.pitch_midi for x in notes)}