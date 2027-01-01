"""§4 標籤解析域:Harte 和弦标签 → root pc + 音程集合 + 拼法字母步。

自 stage2_arrange.py 純機械性拆分(行為零變動)。
根音/品質對照表沿用 stage0_render 詞彙(不 import——stage2 自足,§4)。
"""
from __future__ import annotations

from dataclasses import dataclass

from stage2_common import ArrangeError

# ---------------------------------------------------------------------------
# §4 標籤解析(Harte → root pc + 音程集合 + 拼法字母步)
# ---------------------------------------------------------------------------
# 根音對照表沿用 stage0_render 的 17 个升/降名(不 import——stage2 自足,§4)
ROOTS = {
    "C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4,
    "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9,
    "A#": 10, "Bb": 10, "B": 11,
}

# 品質 → (半音音程, 拼法字母步)。字母步 = 相対根音的 diatonic 字母位移
# (0=同度,2=三度,4=五度/三全音,5=六度,6=七度,1=九度=複合二度)。
# 9 半音在 dim7 是減七度(步 6)而非大字六度(步 5),故逐品質定義。
# 涵蓋:stage0_render QUALITIES 全表 + inventory(10 首)實測 0 未涵蓋。
QUALITIES: dict[str, tuple[tuple[int, ...], tuple[int, ...]]] = {
    "": ((0, 4, 7), (0, 2, 4)), "maj": ((0, 4, 7), (0, 2, 4)),
    "major": ((0, 4, 7), (0, 2, 4)),
    "min": ((0, 3, 7), (0, 2, 4)), "m": ((0, 3, 7), (0, 2, 4)),
    "minor": ((0, 3, 7), (0, 2, 4)),
    "dim": ((0, 3, 6), (0, 2, 4)), "dim7": ((0, 3, 6, 9), (0, 2, 4, 6)),
    "aug": ((0, 4, 8), (0, 2, 4)), "+": ((0, 4, 8), (0, 2, 4)),
    "7": ((0, 4, 7, 10), (0, 2, 4, 6)), "dom7": ((0, 4, 7, 10), (0, 2, 4, 6)),
    "maj7": ((0, 4, 7, 11), (0, 2, 4, 6)),
    "min7": ((0, 3, 7, 10), (0, 2, 4, 6)), "m7": ((0, 3, 7, 10), (0, 2, 4, 6)),
    "minMaj7": ((0, 3, 7, 11), (0, 2, 4, 6)), "mMaj7": ((0, 3, 7, 11), (0, 2, 4, 6)),
    "6": ((0, 4, 7, 9), (0, 2, 4, 5)), "maj6": ((0, 4, 7, 9), (0, 2, 4, 5)),
    "min6": ((0, 3, 7, 9), (0, 2, 4, 5)), "m6": ((0, 3, 7, 9), (0, 2, 4, 5)),
    "sus4": ((0, 5, 7), (0, 3, 4)), "sus2": ((0, 2, 7), (0, 1, 4)),
    "9": ((0, 4, 7, 10, 14), (0, 2, 4, 6, 1)),
    "maj9": ((0, 4, 7, 11, 14), (0, 2, 4, 6, 1)),
    "min9": ((0, 3, 7, 10, 14), (0, 2, 4, 6, 1)),
    "m9": ((0, 3, 7, 10, 14), (0, 2, 4, 6, 1)),
    "5": ((0, 7), (0, 4)),
}
# 未知品質 fallback:根音+[0,3,7](与 stage0_render 同慣例)+ 記帳(§4)
FALLBACK_INTERVALS = (0, 3, 7)
FALLBACK_LETTERS = (0, 2, 4)

_LETTERS = "CDEFGAB"
_NAT_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


@dataclass(frozen=True)
class ParsedChord:
    """解析後的和弦:symbol 原标签 + root pc + 音程 + 拼法字母步。"""
    symbol: str
    root_name: str
    root_pc: int
    quality: str
    intervals: tuple[int, ...]
    letter_steps: tuple[int, ...]
    fallback: bool
    bass_pc: int | None = None


_BASS_DEGREES: dict[str, int] = {
    "1": 0, "b2": 1, "#1": 1, "2": 2, "b3": 3, "#2": 3,
    "3": 4, "4": 5, "#4": 6, "b5": 6, "5": 7, "#5": 8,
    "b6": 8, "6": 9, "b7": 10, "7": 11,
}


def parse_chord(symbol: str) -> ParsedChord | None:
    """Harte 記譜 → ParsedChord;'N'/'X'/空 → None(無和弦,§4)。

    未知品質不報錯:用 fallback [0,3,7] 並標 fallback=True(呼叫端記帳)。
    壞 root → ArrangeError(不静默吞)。裸 root(無冒号)= major。
    """
    if symbol in ("N", "X", ""):
        return None
    root_s, _, qual = symbol.partition(":")
    root_pc = ROOTS.get(root_s)
    if root_pc is None:
        raise ArrangeError(f"无法解析的根音:{root_s!r}(来自 {symbol!r})")
    qual_base, _, bass_raw = qual.partition("/")
    spec = QUALITIES.get(qual_base)
    if spec is None:
        spec, fallback = (FALLBACK_INTERVALS, FALLBACK_LETTERS), True
    else:
        fallback = False
    bass_pc: int | None = None
    if bass_raw:
        b = bass_raw.strip()
        if b in ROOTS:
            bass_pc = ROOTS[b]
        elif b in _BASS_DEGREES:
            bass_pc = (root_pc + _BASS_DEGREES[b]) % 12
    return ParsedChord(symbol, root_s, root_pc, qual_base, spec[0], spec[1], fallback, bass_pc=bass_pc)


def chord_tones(parsed: ParsedChord) -> list[tuple[int, int, int]]:
    """和弦音 → [(semi, letter_step, pc)],依 pc 去重(理论不碰撞)。"""
    tones: list[tuple[int, int, int]] = []
    seen: set[int] = set()
    for semi, lstep in zip(parsed.intervals, parsed.letter_steps):
        pc = (parsed.root_pc + semi) % 12
        if pc not in seen:
            seen.add(pc)
            tones.append((semi, lstep, pc))
    return tones


def apply_omission_policy(tones: list[tuple[int, int, int]],
                          ) -> tuple[list[tuple[int, int, int]], list[int]]:
    """音數 >5 的省略政策(§6):先丟 9/11 類延伸音(semi≥13),再丟五度(semi=7)。

    回傳 (保留音, 被丟 semi 清单);被丟者進 arrangement.json 記帳。
    """
    if len(tones) <= 5:
        return tones, []
    kept = [t for t in tones if t[0] < 13]
    dropped = [t[0] for t in tones if t[0] >= 13]
    if len(kept) > 5:
        dropped += [t[0] for t in kept if t[0] == 7]
        kept = [t for t in kept if t[0] != 7]
    return kept, dropped
