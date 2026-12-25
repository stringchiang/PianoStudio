"""階段 2 共用基礎:錯誤類型、規範音符事件、路徑常量。

自 stage2_arrange.py 純機械性拆分(行為零變動);模組劃分沿
Docs/design-stage2-accompaniment.md 的網域:
chords(§4)/grid(§5)/voicing(§6)/pattern(§7)/score(§8)/pipeline/selftest(§12)。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
MUSESCORE_EXE = Path(r"C:\Program Files\MuseScore 4\bin\MuseScore4.exe")


class ArrangeError(Exception):
    """設定/輸入/內容錯誤(exit 2 或逐曲失敗記録)。"""


@dataclass(frozen=True)
class NoteEvent:
    """規範音符(quantized 網格;onset/dur 以 beat 為単位,§8)。

    spelling = (step, alter, octave) 拼法(§8:沿用 BTC 升降名);None →
    music21 默认拼法(仅 self-test 合成路徑)。
    """
    staff: str        # "RH" / "LH"
    onset: float      # 絕對 beat 索引(可半;arp 八分)
    dur: float        # beat 數
    midi: int
    spelling: tuple[str, int, int] | None = None
