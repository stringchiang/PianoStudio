"""[K] key 估計(K-S)、拼譜規則表與 source 標記(§7)。

§7.1 Key:Krumhansl-Schmuckler(先驗:survey L181,Sheet Sage 同方法)。
  輸入 chroma = A2 和弦(時長加權、經 stage2_chords 解析取和弦音 pc)
  + 旋律 notes(時長加權)合并。輸出 key(tonic pc + mode)+ top1/top2 margin;
  margin < 0.05 → proofread「key 不確定」。stage2 的「最常見 root」简单估計不沿用。
§7.2 Spelling(推測層;先驗規則表写死):
  - 調性內音級 → 該調自然拼法( detected);
  - 非調性音級 → 固定升降規則:**升側預設**;例外表 = 降記號調全集
    (FLAT_SPELLING_KEYS,實作時全列 12 調;self-test 12 調全覆蓋 + 與
    「調號含降記號」推導規則交叉验证)。
  - 和弦符號:根音名非調性內名、而其等音名在調性內 → 重拼(inferred +
    "chord_respell");其餘原樣(detected)。
§7.3 source 標記:每 note/ChordSymbol 帶 source(detected|inferred)+ reason;
  低信心(<0.3)→ inferred + "low_confidence";拼譜覆盖 → "spelling_override"。

music21 警鐘(§7.2):拼譜实作用 (step, alter, octave) 三元組、由 stage3_score
  以 `Pitch(accidental=)` 構造(`Pitch(alter=)` 静默吞陷阱、stage2 §8.1.3)。
"""
from __future__ import annotations

import numpy as np

from stage2_chords import (ROOTS, _LETTERS, _NAT_PC, chord_tones,  # reuse(唯讀)
                           parse_chord)
from stage3_common import (KEY_MARGIN_UNCERTAIN, LOW_CONFIDENCE, LeadSheetError,
                           QuantNote, RawNote)

# ---------------------------------------------------------------------------
# K-S profiles(Krumhansl-Kessler 1990 標准值;先驗写死)
# ---------------------------------------------------------------------------
KS_PROFILES: dict[str, list[float]] = {
    "major": [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52,
              5.19, 2.39, 3.66, 2.29, 2.88],
    "minor": [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54,
              4.75, 3.98, 2.69, 3.34, 3.17],
}

MAJOR_DEG = (0, 2, 4, 5, 7, 9, 11)     # 自然大調音級(半音、対主音)
MINOR_DEG = (0, 2, 3, 5, 7, 8, 10)     # 自然小調音級

# 估計 key 的 tonic 命名表(pc → 名;先驗:流行譜慣例 Eb/Ab/Bb 降側、C#/F# 升側)
TONIC_NAME_BY_PC = {0: "C", 1: "C#", 2: "D", 3: "Eb", 4: "E", 5: "F",
                    6: "F#", 7: "G", 8: "Ab", 9: "A", 10: "Bb", 11: "B"}

# §7.2 例外表(全列):降記號調 → 非調性音級用降側拼法;其余(升側預設)用升側。
# 降側完整集 = 6 降側大調(F–Gb)+ 7 降側自然小調(D–Ab;Ab minor=7 降、Cb 大調
# 関係小調——「関係小調 of 6 降側大調」的列法會漏它);self-test 與「調號含 b」
# 推導(_key_signature_has_flat)交叉验证 24 調全一致。
# 注:5+ 降側調的調性外音級全為自然音(表永不触發)——完整列為一致性、非行為。
FLAT_SPELLING_KEYS = frozenset({
    ("F", "major"), ("Bb", "major"), ("Eb", "major"),
    ("Ab", "major"), ("Db", "major"), ("Gb", "major"),
    ("D", "minor"), ("G", "minor"), ("C", "minor"),
    ("F", "minor"), ("Bb", "minor"), ("Eb", "minor"),
    ("Ab", "minor"),
})

# 非調性音級固定拼法(升側/降側;pc → (step, alter))
SHARP_SPELL = {1: ("C", 1), 3: ("D", 1), 6: ("F", 1), 8: ("G", 1), 10: ("A", 1)}
FLAT_SPELL = {1: ("D", -1), 3: ("E", -1), 6: ("G", -1), 8: ("A", -1), 10: ("B", -1)}
NATURAL_SPELL = {0: ("C", 0), 2: ("D", 0), 4: ("E", 0), 5: ("F", 0),
                 7: ("G", 0), 9: ("A", 0), 11: ("B", 0)}


# ---------------------------------------------------------------------------
# §7.1 K-S key 估計
# ---------------------------------------------------------------------------
def _pearson(a: np.ndarray, b: np.ndarray) -> float:
    ac, bc = a - a.mean(), b - b.mean()
    na, nb = np.linalg.norm(ac), np.linalg.norm(bc)
    if na < 1e-12 or nb < 1e-12:
        return 0.0
    return float(np.dot(ac, bc) / (na * nb))


def ks_rank(chroma: np.ndarray) -> list[tuple[float, str, str]]:
    """chroma → 24 個 (tonic, mode) 的 K-S 相關降序列。(r, tonic 名, mode)。"""
    chroma = np.asarray(chroma, dtype=float)
    if chroma.shape != (12,):
        raise LeadSheetError(f"chroma 形态异常:{chroma.shape}(需 (12,))")
    out: list[tuple[float, str, str]] = []
    for mode, prof in KS_PROFILES.items():
        pv = np.array(prof, dtype=float)
        for tonic_pc in range(12):
            rot = np.roll(pv, tonic_pc)          # profile 対位至 tonic
            out.append((_pearson(chroma, rot), TONIC_NAME_BY_PC[tonic_pc], mode))
    out.sort(key=lambda x: (-x[0], x[1], x[2]))  # 确定性 tie-break
    return out


def estimate_key(chroma: np.ndarray) -> dict:
    """K-S 估計:回傳 {tonic, mode, margin, top2, uncertain, empty_chroma}(§7.1)。"""
    empty_chroma = bool(float(np.sum(np.abs(chroma))) <= 1e-12)
    ranked = ks_rank(chroma)
    if not ranked:
        raise LeadSheetError("K-S 估計失敗(空排名)")
    best, second = ranked[0], ranked[1]
    margin = best[0] - second[0]
    return {"tonic": best[1], "mode": best[2],
            "r_top1": round(best[0], 4), "r_top2": round(second[0], 4),
            "margin": round(margin, 4),
            "top2": f"{second[1]} {second[2]}",
            "uncertain": True if empty_chroma else (margin < KEY_MARGIN_UNCERTAIN),
            "empty_chroma": empty_chroma}


def build_chroma(chord_segments: list[dict], notes: list[RawNote]) -> np.ndarray:
    """§7.1 輸入 chroma:A2 和弦(時長加權)+ 旋律 notes(時長加權)合并。

    和弦音 = stage2_chords 解析(根音+品質音程 → pc;N/X 不贡献)。
    """
    chroma = np.zeros(12)
    for seg in chord_segments:
        symbol = seg.get("chord", "")
        parsed = parse_chord(symbol)
        if parsed is None:
            continue
        dur = max(float(seg["end"]) - float(seg["start"]), 0.0)
        for _semi, _lstep, pc in chord_tones(parsed):
            chroma[pc] += dur
    for rn in notes:
        dur = max(rn.end_s - rn.start_s, 0.0)
        chroma[rn.pitch_midi % 12] += dur
    return chroma


# ---------------------------------------------------------------------------
# §7.2 Spelling
# ---------------------------------------------------------------------------
def diatonic_map(tonic_name: str, mode: str) -> tuple[dict[int, tuple[str, int]], set[str]]:
    """(tonic 名, mode) → ({pc: (step, alter)}, 調性內名集合)。

    字母自 tonic 字母順序推導;alter = (pc − 字母自然 pc) mod 12 映到 (-6, 6]。
    含 E#/B#/Cb 等理論拼法(F# 調的 E#、Gb 調的 Cb 等)——music21 accidental= 可構造。
    """
    key_sig_roots = {**ROOTS, "Cb": 11}
    if tonic_name not in key_sig_roots:
        raise LeadSheetError(f"tonic 名不在 17 名表内:{tonic_name!r}")
    letter0 = tonic_name[0]
    tonic_pc = key_sig_roots[tonic_name]
    deg = MAJOR_DEG if mode == "major" else MINOR_DEG
    out: dict[int, tuple[str, int]] = {}
    names: set[str] = set()
    for i, d in enumerate(deg):
        pc = (tonic_pc + d) % 12
        step = _LETTERS[(_LETTERS.index(letter0) + i) % 7]
        alter = (pc - _NAT_PC[step]) % 12
        if alter > 6:
            alter -= 12
        out[pc] = (step, alter)
        names.add(step + ("#" * alter if alter > 0 else "b" * (-alter)))
    return out, names


def is_flat_key(tonic_name: str, mode: str) -> bool:
    """降側調判定 = 例外表 FLAT_SPELLING_KEYS(与「調號含 b」推導等价、self-test 交叉験)。"""
    return (tonic_name, mode) in FLAT_SPELLING_KEYS


def _key_signature_has_flat(tonic_name: str, mode: str) -> bool:
    """独立推導(交叉験証用):調號五度circle 内任何降記號 → True。"""
    dmap, _ = diatonic_map(tonic_name, mode)
    return any(alter < 0 for _pc, (_s, alter) in dmap.items())


def spell_melody_note(midi: int, tonic_name: str, mode: str) -> tuple[tuple[str, int, int], bool]:
    """旋律音符拼譜 → ((step, alter, octave), 是否覆盖(inferred))。

    調性內 → 自然拼法(detected);調性外自然音級 → 自然拼法(detected、無歧義);
    調性外变化音級 → 升側預設/降側調例外(inferred + spelling_override、§7.2)。
    octave 由目標 midi 与拼法反推(精確还原、violations 覆核)。
    """
    dmap, _names = diatonic_map(tonic_name, mode)
    pc = midi % 12
    key_sig_roots = {**ROOTS, "Cb": 11}
    if pc in dmap:
        step, alter = dmap[pc]
        override = False
    elif mode == "minor" and pc == (key_sig_roots[tonic_name] + 11) % 12:
        # Harmonic-minor leading tone (e.g. C# in D minor, F# in G minor)
        step = _LETTERS[(_LETTERS.index(tonic_name[0]) + 6) % 7]
        alter = (pc - _NAT_PC[step]) % 12
        if alter > 6:
            alter -= 12
        override = True
    elif pc in NATURAL_SPELL:
        step, alter = NATURAL_SPELL[pc]
        override = False
    else:
        table = FLAT_SPELL if is_flat_key(tonic_name, mode) else SHARP_SPELL
        step, alter = table[pc]
        override = True
    octave = (midi - alter - _NAT_PC[step]) // 12 - 1
    return (step, alter, octave), override


def respell_chord_root(root_name: str, quality: str,
                       in_key_names: set[str]) -> tuple[str, bool]:
    """§7.2 和弦重拼:根音名非調性內、等音名在調性內 → 重拼(回傳 (新根音名, 是否重拼))。

    仅根音名層面判定(pc 層面等音恒同調性——「等音在調內」指其**拼法名**在調內、
    如 Ab 調的 A# → Bb)。其余原樣。
    """
    if root_name in in_key_names:
        return root_name, False
    pc = ROOTS[root_name]
    for alt_name, alt_pc in ROOTS.items():
        if alt_pc == pc and alt_name != root_name and alt_name in in_key_names:
            return alt_name, True
    return root_name, False


# ---------------------------------------------------------------------------
# §7.3 source 標記(音符級)
# ---------------------------------------------------------------------------
def mark_notes_source(notes: list[QuantNote], tonic_name: str, mode: str
                      ) -> list[dict]:
    """對量化後音符拼譜 + source 標記;回傳拼譜覆盖清單(每筆有 reason,§7.3)。

    就地更新 QuantNote.spelling/source/reason;覆盖清單元素 =
    {idx, midi, pc, spelling, policy, key}。确定性:同輸入同輸出。
    """
    overrides: list[dict] = []
    for i, qn in enumerate(notes):
        reasons: list[str] = []
        spelling, override = spell_melody_note(qn.midi, tonic_name, mode)
        qn.spelling = spelling
        if override:
            reasons.append("spelling_override")
            overrides.append({"idx": i, "midi": qn.midi, "pc": qn.midi % 12,
                              "spelling": f"{spelling[0]}{'#' * spelling[1] if spelling[1] > 0 else 'b' * (-spelling[1])}",
                              "policy": "flat" if is_flat_key(tonic_name, mode) else "sharp",
                              "key": f"{tonic_name} {mode}"})
        if qn.confidence < LOW_CONFIDENCE:
            reasons.append("low_confidence")
        qn.source = "inferred" if reasons else "detected"
        qn.reason = "; ".join(reasons) if reasons else None
    return overrides