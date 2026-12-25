"""[S] 譜面域:music21 lead sheet 構造(旋律單譜 + ChordSymbol)、匯出鏈、
PDF(MuseScore 4 CLI)與 round-trip 驗證(§8;獨立於写出路徑)。

music21 10.5.2 陷阱(§8.1/stage2 §8.1/spike 批次 A,實作必讀):
- ① 写出永远显式 `score.write("musicxml", fp=...)`(没有 converter.write;不帶 fp 会写 CWD)。
- ③ `Pitch(alter=)` 被 **keywords 静默吞——必须 `accidental=`(本模塊 mk_pitch)。
- ⑦ MetronomeMark 挂 Part/Score 層会被 MusicXML 無聲丢——必须 `measure_1.insert(0, mm)`。
- ④ 没有 note.Chord(此模塊不用 Chord、單聲部旋律)。
- notesAndRests/recurse().notes 計數含 ChordSymbol(實測)→ round-trip 以
  `isinstance(el, harmony.Harmony)` 排除。
- 产出不确定性口徑(§8.2):.mid byte-identical;.musicxml/.pdf 内容等價即可。
"""
from __future__ import annotations

import copy
import re
import subprocess
from collections import Counter
from pathlib import Path

from stage2_chords import ROOTS  # reuse(唯讀)
from stage3_common import MUSESCORE_EXE, ChordPlacement, QuantNote, LeadSheetError
from stage3_quantize import QuantGrid, SplitFragment

# A2 品質标签 → music21 chordKind(全列 stage2 QUALITIES 鍵;實測 22/22 構造成功)
A2_QUALITY_TO_KIND: dict[str, str] = {
    "": "major", "maj": "major", "major": "major",
    "min": "minor", "m": "minor", "minor": "minor",
    "7": "dominant", "dom7": "dominant",
    "maj7": "major-seventh", "min7": "minor-seventh", "m7": "minor-seventh",
    "minMaj7": "minor-major-seventh", "mMaj7": "minor-major-seventh",
    "dim": "diminished", "dim7": "diminished-seventh",
    "aug": "augmented", "+": "augmented",
    "6": "major-sixth", "maj6": "major-sixth",
    "min6": "minor-sixth", "m6": "minor-sixth",
    "sus4": "suspended-fourth", "sus2": "suspended-second",
    "9": "ninth", "maj9": "major-ninth", "min9": "minor-ninth", "m9": "minor-ninth",
    "5": "power",
}
# 未知品質 fallback:minor 三和弦(与 stage2 FALLBACK_INTERVALS (0,3,7) 同慣例)+ 記帳
FALLBACK_KIND = "minor"


def a2_kind(symbol: str) -> tuple[str, bool]:
    """A2 标签("F#:min"/"A")→ (music21 kind, 是否 fallback)。N/X 不该進此函數。"""
    _root, sep, qual = symbol.partition(":")
    if not sep:
        return A2_QUALITY_TO_KIND[""], False
    kind = A2_QUALITY_TO_KIND.get(qual)
    if kind is None:
        return FALLBACK_KIND, True
    return kind, False


def make_chord_symbol(root_name: str, kind: str):
    """ChordSymbol(root=, kind=) 構造。

    不用 `ChordSymbol(figure=)`——實測 figure 語法吃不了降側根音
    ("Bbm"/"Ebmaj7" → ValueError);root=/kind= 22/22 kind 全通過(spike 後实測)。
    """
    from music21 import harmony  # type: ignore
    if root_name not in ROOTS:
        raise LeadSheetError(f"和弦根音名无效:{root_name!r}")
    try:
        return harmony.ChordSymbol(root=root_name, kind=kind)
    except Exception:
        return harmony.ChordSymbol(root=root_name, kind=FALLBACK_KIND)


def build_leadsheet_score(fragments: list[SplitFragment], qnotes: list[QuantNote],
                          chord_placements: list[ChordPlacement], qg: QuantGrid,
                          tonic: str, mode: str, n_measures: int):
    """QuantNote/ fragments + ChordPlacement → music21 Score(單 Staff、§8.1)。

    結構:Score → 單 Part(partName="Melody")→ 每小節一 Measure → 每小節一 Voice;
    gap 填明示 Rest;ChordSymbol 放小節層(对应 note 位置)。
    調號 = §7.1 估計;拍號 = §6;MetronomeMark = BPM(**陷阱⑦:进 measure 1**)。
    """
    from music21 import (clef, key, meter, note,  # type: ignore
                         pitch, stream, tempo)

    try:
        key_obj = key.Key(tonic, mode)
    except Exception:
        key_obj = key.Key(tonic.lower(), mode)

    spm = qg.slots_per_measure
    score = stream.Score()
    part = stream.Part()
    try:
        part.partName = "Melody"
    except Exception:
        pass

    frags_by_measure: dict[int, list[SplitFragment]] = {}
    for f in fragments:
        frags_by_measure.setdefault(f.slot_on // spm, []).append(f)
    chords_by_measure: dict[int, list[ChordPlacement]] = {}
    for cp in chord_placements:
        chords_by_measure.setdefault(cp.slot // spm, []).append(cp)

    def mk_pitch(qn: QuantNote) -> pitch.Pitch:
        st, al, oc = qn.spelling if qn.spelling else (None, None, None)  # type: ignore
        if st is None:
            return pitch.Pitch(midi=qn.midi)
        # 陷阱③:必须 accidental=(alter= 被 **keywords 静默吞)
        return pitch.Pitch(step=st, accidental=al, octave=oc)

    for k in range(n_measures):
        m = stream.Measure(number=k + 1)
        if k == 0:
            m.insert(0, clef.TrebleClef())
            m.insert(0, meter.TimeSignature(f"{qg.ts}/4"))
            m.insert(0, key_obj)
            m.insert(0, tempo.MetronomeMark(number=qg.bpm))   # 陷阱⑦:measure 層
        v = stream.Voice()
        cur = 0.0
        for f in sorted(frags_by_measure.get(k, []), key=lambda x: (x.slot_on, x.midi)):
            off = (f.slot_on - k * spm) / 4.0
            if off > cur + 1e-9:
                v.insert(cur, note.Rest(quarterLength=off - cur))
            v.insert(off, note.Note(pitch=mk_pitch(qnotes[f.note_idx]),
                                    quarterLength=f.dur_slots / 4.0))
            cur = off + f.dur_slots / 4.0
        if cur < qg.ts - 1e-9:
            v.insert(cur, note.Rest(quarterLength=qg.ts - cur))
        m.insert(0, v)
        for cp in sorted(chords_by_measure.get(k, []), key=lambda x: x.slot):
            cs = make_chord_symbol(cp.root_name, cp.kind)
            m.insert((cp.slot - k * spm) / 4.0, cs)
        part.append(m)
    score.append(part)
    return score


def export_mid_musicxml(score, mid_path: Path, xml_path: Path) -> None:
    """MIDI + MusicXML 写出(陷阱①/⑧:永远显式 fp)。

    MIDI = 纯旋律线(設計稿 L171「MIDI 匯出=量化後網格時值」+ L260 三方一致口徑:
    melody.json ↔ .mid ↔ .musicxml 的 note 數/pc 集合/時值總和)。music21 10.5.2
    的 MIDI 匯出会把 ChordSymbol 洩漏為實際音符(源碼 translate.py:1402 標
    "TODO: skip Harmony";实測:譜内**除最後一個外**的每個符號都会以内部三和弦
    洩漏、時值隨 rest 結構而變——合成 self-test 實锤)→ MIDI 匯出前 deep-copy
    移除全部 Harmony。MusicXML/PDF 保留和弦符號(<harmony> 為正確表示;
    roundtrip_musicxml 以 Harmony 過濾、口徑不变)。
    """
    from music21 import harmony  # type: ignore
    score.write("musicxml", fp=str(xml_path))
    midi_score = copy.deepcopy(score)
    for cs in list(midi_score.recurse().getElementsByClass(harmony.Harmony)):
        site = cs.activeSite
        if site is not None:
            site.remove(cs)
    midi_score.write("midi", fp=str(mid_path))


def pdf_page_count(pdf_path: Path) -> int:
    """PDF 頁數(page object 自計;/Type /Page 排除 /Type /Pages;spike canary 实測)。"""
    data = pdf_path.read_bytes()
    return len(re.findall(rb"/Type\s*/Page(?![s])", data))


def export_musescore_pdf(musicxml_path: Path, pdf_path: Path,
                         timeout_s: int = 300) -> dict:
    """MuseScore 4 CLI → PDF(§8.2;converter mode)。未安裝 → skipped(不阻塞)。

    驗收口徑(§15.3):%PDF 開頭 + >10KB + 頁數 ≥1。
    """
    if not MUSESCORE_EXE.is_file():
        return {"skipped": f"MuseScore 未安装({MUSESCORE_EXE})"}
    try:
        r = subprocess.run(
            [str(MUSESCORE_EXE), "-o", str(pdf_path), str(musicxml_path)],
            capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"MuseScore 超时(>{timeout_s}s)"}
    if not pdf_path.is_file():
        err = f"PDF 未产出(exit={r.returncode})"
        if r.stderr.strip():
            err += " stderr:" + r.stderr.strip()[:200]
        return {"ok": False, "exit": r.returncode, "error": err}
    data = pdf_path.read_bytes()
    size = len(data)
    head = data[:5]
    pages = pdf_page_count(pdf_path)
    ok = r.returncode == 0 and size > 10 * 1024 and head == b"%PDF-" and pages >= 1
    return {"ok": ok, "exit": r.returncode, "size": size, "pages": pages,
            "error": "" if ok else
            f"exit={r.returncode} size={size} head={head!r} pages={pages}"}


# ---------------------------------------------------------------------------
# Round-trip 驗證(§10①;獨立於写出路徑;比對基准 = 譜面片段 fragments)
# ---------------------------------------------------------------------------
def _want_sets(fragments: list[SplitFragment], qnotes: list[QuantNote],
               slot_dur: float) -> tuple[Counter, set, float]:
    want = Counter((qnotes[f.note_idx].midi, f.dur_slots) for f in fragments)
    pc_set = {qnotes[f.note_idx].midi % 12 for f in fragments}
    dur_total = sum(f.dur_slots * slot_dur for f in fragments)
    return want, pc_set, dur_total


def roundtrip_midi(mid_path: Path, fragments: list[SplitFragment],
                   qnotes: list[QuantNote], slot_dur: float) -> dict:
    """写出 .mid → pretty_midi 重讀 → note 數/pc 集合/時值總和 == 譜面片段?"""
    import pretty_midi
    want, want_pc, want_dur = _want_sets(fragments, qnotes, slot_dur)
    pm = pretty_midi.PrettyMIDI(str(mid_path))
    got_notes = [nt for inst in pm.instruments for nt in inst.notes]
    # pretty_midi 0.2.11 的 nt.start/end/pitch 可能是 numpy 標量 → 邊界一律
    # 转 Python 型(JSON 序列化;合成 self-test 实測 np.bool_/np.float64 洩漏)
    got = Counter((int(nt.pitch),
                   int(round((float(nt.end) - float(nt.start)) / slot_dur)))
                  for nt in got_notes)
    got_pc = {int(nt.pitch) % 12 for nt in got_notes}
    got_dur = float(sum(float(nt.end) - float(nt.start) for nt in got_notes))
    # MIDI tempo 標記為整數 μs/quarter → 秒長有 <1ms 級誤差;容差 = max(20ms, 0.1%)
    dur_ok = bool(abs(got_dur - want_dur) <= max(0.02, 0.001 * want_dur))
    n_ok = len(got_notes) == sum(want.values())
    ok = bool((got == want) and (got_pc == want_pc) and dur_ok and n_ok)
    return {"ok": ok, "n_want": sum(want.values()), "n_got": len(got_notes),
            "pc_match": got_pc == want_pc, "dur_ok": dur_ok,
            "dur_total_want_s": round(want_dur, 3),
            "dur_total_got_s": round(got_dur, 3),
            "diff": "" if ok else str(list((want - got).items())[:5])}


def roundtrip_musicxml(xml_path: Path, fragments: list[SplitFragment],
                       qnotes: list[QuantNote]) -> dict:
    """写出 .musicxml → music21 重解析 → (midi, quarterLength) multiset/pc/時值相等?

    ChordSymbol 在重解析後会出现在 recurse().notes(實測)→ 以 Harmony 排除。
    """
    from music21 import converter, harmony  # type: ignore
    want = Counter((qnotes[f.note_idx].midi, round(f.dur_slots / 4.0, 6))
                   for f in fragments)
    want_pc = {qnotes[f.note_idx].midi % 12 for f in fragments}
    want_dur_ql = sum(f.dur_slots / 4.0 for f in fragments)
    s = converter.parse(str(xml_path))
    # 非標準時值(如 1.25/2.5 QL)导出时拆成 tie 链(probe13 実據:5 note 元素/4 tie;
    # 重讀不自动合并)→ stripTies 还原譜面意圖。只合并显式 tie 链、不碰無 tie
    # 相鄰同音高音符(stripTies 文档:"Find all notes that are tied");跨線切割片段
    # 無 tie、不受影響。实曲煙霧実據:合并前 1.25 QL 音符 13 支誤報 diff。
    s.stripTies(inPlace=True)
    got: Counter = Counter()
    for el in s.recurse().notes:
        if isinstance(el, harmony.Harmony):
            continue
        if getattr(el, "isChord", False):
            for p in el.pitches:
                got[(p.midi, round(float(el.quarterLength), 6))] += 1
        else:
            got[(el.pitch.midi, round(float(el.quarterLength), 6))] += 1
    got_pc = {m % 12 for (m, _q) in got}
    got_dur_ql = sum(ql for (_m, ql) in got.elements())
    n_got = sum(got.values())
    dur_ok = bool(abs(got_dur_ql - want_dur_ql) <= 1e-6)
    ok = bool((got == want) and (got_pc == want_pc) and dur_ok
              and n_got == sum(want.values()))
    return {"ok": ok, "n_want": sum(want.values()), "n_got": n_got,
            "pc_match": got_pc == want_pc, "dur_ok": dur_ok,
            "dur_total_want_ql": round(want_dur_ql, 4),
            "dur_total_got_ql": round(got_dur_ql, 4),
            "diff": "" if ok else str(list((want - got).items())[:5])}