"""階段 3 共用基礎:錯誤類型、資料結構、先驗參數表、選參報告常量、schema 鍵。

規格:Docs/design-stage3-melody-leadsheet.md(§5.2 參數組/§5.4 schema/§11 拆分)。
慣例沿 stage2:REPO_ROOT/路徑常量/中文註解;确定性產物不寫時間戳。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
MUSESCORE_EXE = Path(r"C:\Program Files\MuseScore 4\bin\MuseScore4.exe")

# 音檔副檔名(沿 stage1 AUDIO_EXTS 慣例;PowerShell 不展開 glob、自行比對)
AUDIO_EXTS = (".wav", ".mp3", ".flac", ".ogg", ".oga", ".m4a", ".aac")

# 量化/拼譜先驗常量(§6:16 分網格;§7.2:升側預設拼法)
SUBDIVISION = 16                       # 16 分音符網格(§6 先驗,写死)
SHORT_NOTE_MS = 80                     # §5.3 假陽性過濾:相鄰兩 note 皆 <80ms
SHORT_INTERVAL_ST = 12                 # §5.3:且音程 >12 半音 → 剔除較短者
LOW_CONFIDENCE = 0.3                   # §5.4/§7.3:confidence < 0.3 → inferred
KEY_MARGIN_UNCERTAIN = 0.05            # §7.1:K-S top1−top2 margin < 0.05 → key 不確定
NO_VOCAL_GATE = 0.01                   # §4:vocals RMS / 全曲 RMS < 0.01 → 警告不阻斷
VOCAB_FREQ_LOW = 41                    # §5.2 超範圍定義:F2–C6 = midi 41–84 閉區間
VOCAB_FREQ_HIGH = 84
DUR_TOL_SLOTS = 0.5                    # §6:容差 = 半個 16 分(note 時值口徑,見 stage3_quantize 註解)


class LeadSheetError(Exception):
    """設定/輸入/內容錯誤(exit 2 或逐曲失敗記録)。"""


# ---------------------------------------------------------------------------
# §5.2 Basic Pitch 參數組(先註冊;選定結果 = P1,写死為預設)
# ---------------------------------------------------------------------------
BP_PARAM_SETS: dict[str, dict] = {
    # P0 = 套件預設(僅作 provenance 記帳;§5.2 選定 P1)
    "P0": {"onset_threshold": 0.5, "frame_threshold": 0.3,
           "minimum_note_length": 127.7, "minimum_frequency": None,
           "maximum_frequency": None},
    # P1 = vocal-tuned(選定組;P1 參數写死為正式跑預設)
    "P1": {"onset_threshold": 0.35, "frame_threshold": 0.2,
           "minimum_note_length": 250.0, "minimum_frequency": 75.0,
           "maximum_frequency": 1200.0},
}
BP_CHOSEN_SET = "P1"    # §5.2 選定(2026-12-25 批次 C:pooled 超範圍率 0.73% vs 3.32%)

# sel5 選參報告實據(C:\Temp\opencode\stage3-spike\sel5\selection-report.md;
# melody.json selection_metrics provenance 表。超範圍 = pitch_midi 不在 [41,84])
SELECTION_PER_SONG: dict[str, dict] = {
    "RWC_P041": {"P0": {"notes": 305, "out_of_range": 19, "rate": 0.0623},
                 "P1": {"notes": 275, "out_of_range": 8, "rate": 0.0291}},
    "RWC_P062": {"P0": {"notes": 362, "out_of_range": 12, "rate": 0.0331},
                 "P1": {"notes": 325, "out_of_range": 2, "rate": 0.0062}},
    "RWC_P079": {"P0": {"notes": 660, "out_of_range": 30, "rate": 0.0455},
                 "P1": {"notes": 554, "out_of_range": 1, "rate": 0.0018}},
    "adele-someone-like-you": {"P0": {"notes": 759, "out_of_range": 11, "rate": 0.0145},
                               "P1": {"notes": 536, "out_of_range": 3, "rate": 0.0056}},
    "rihanna-stay": {"P0": {"notes": 476, "out_of_range": 13, "rate": 0.0273},
                     "P1": {"notes": 362, "out_of_range": 1, "rate": 0.0028}},
}
SELECTION_POOLED = {"P0": {"notes": 2562, "out_of_range": 85, "rate": 0.0332},
                    "P1": {"notes": 2052, "out_of_range": 15, "rate": 0.0073}}
SELECTION_CHOSEN = "P1"
SELECTION_RULE = ("先註冊規則:取 5 首 pooled 超範圍率較低組(Σ超範圍/Σ總 notes);"
                  "差距 <0.3pp → 取 P1。實測差距 2.59pp → P1 勝出(保守条款未动用)。")


# ---------------------------------------------------------------------------
# 資料結構(§5.4 note events / §6 量化產物 / §8.1 和弦放置)
# ---------------------------------------------------------------------------
@dataclass
class RawNote:
    """Basic Pitch 原始 note event(§5.4;velocity 為 derived 欄位)。

    BP 0.4.0 回傳 (start_s, end_s, pitch_midi, amplitude, pitch_bends) 元組、
    無獨立 velocity → velocity = round(127 × amplitude)(spike 批次 A 實據)。
    """
    start_s: float
    end_s: float
    pitch_midi: int
    amplitude: float

    @property
    def velocity(self) -> int:          # derived(§5.4;非 detected)
        return round(127 * self.amplitude)

    @property
    def confidence(self) -> float:      # §5.3:amplitude proxy(heuristic、非校準機率)
        return self.amplitude

    def to_dict(self) -> dict:
        return {"start_s": round(self.start_s, 4), "end_s": round(self.end_s, 4),
                "pitch_midi": self.pitch_midi, "velocity": self.velocity,
                "amplitude": round(self.amplitude, 4),
                "confidence": round(self.confidence, 4)}


@dataclass
class QuantNote:
    """量化後音符(16 分網格 slot;§6)。source/reason 語意見 §7.3。

    spelling = (step, alter, octave) 拼法(§7.2;None → 尚未拼譜)。
    devs = 構成原始 note 的端點偏差 [(onset_slot_dev, offset_slot_dev), ...](slot 單位)。
    dev_s = 最大端點偏差(秒;melody.json quantized_dev_s 用;量化時注入)。
    """
    slot_on: int
    slot_off: int
    midi: int
    amplitude: float
    confidence: float
    dev_s: float = 0.0
    devs: list[tuple[float, float]] = field(default_factory=list)
    n_raw: int = 1                      # 構成原始 note 數(合併 >1)
    source: str = "detected"
    reason: str | None = None
    spelling: tuple[str, int, int] | None = None

    @property
    def dur_slots(self) -> int:
        return self.slot_off - self.slot_on


@dataclass
class ChordPlacement:
    """和弦符號放置(§8.1):A2 段錨點 beat → 16 分 slot → 譜小節位置。"""
    symbol: str                         # A2 原標籤(如 "F#:min")
    root_name: str                      # 譜面用根音名(可能 respell 後)
    kind: str                           # music21 chordKind(如 "minor")
    slot: int
    source: str = "detected"            # §7.3:respell → inferred
    reason: str | None = None
    anchor_beat: int = -1
    anchor_snapped: bool = False        # 段内無 beat → 就近吸附(記帳)

    @property
    def figure_a2(self) -> str:
        """A2 記法圖形(respell 後;僅供記帳/proofread,非 music21 figure)。"""
        qual = self.symbol.partition(":")[2]
        return f"{self.root_name}:{qual}" if qual else self.root_name


# ---------------------------------------------------------------------------
# resume / schema 檢查鍵(§11;沿 stage2 output_is_ready 慣例)
# ---------------------------------------------------------------------------
LEADSHEET_REQUIRED_KEYS = ("song_id", "source_json", "source_audio", "grid_source",
                           "grid", "quantize", "key", "spelling_overrides",
                           "chord_respells", "chords", "source_counts",
                           "bp_params", "violations", "roundtrip", "pdf",
                           "warnings", "notes")
MELODY_REQUIRED_KEYS = ("song_id", "source_audio", "source_json", "demucs",
                        "bp_params", "postprocess", "notes", "selection_metrics")