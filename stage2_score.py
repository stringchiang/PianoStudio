"""§8 譜面域:調號估計、拼法、music21 Score 構造、MuseScore PDF 匯出、
Round-trip 驗證(§12.7;獨立於写出路徑)。

自 stage2_arrange.py 純機械性拆分(行為零變動)。
music21 10.5.2 陷阱見 build_score 内註解(§8.1:Pitch 用 accidental= 非 alter=;
Score 直接含 PartStaff×2;Chord 在 music21.chord)。
"""
from __future__ import annotations

import re
import subprocess
from collections import Counter
from pathlib import Path

from stage2_chords import ROOTS, _LETTERS, _NAT_PC
from stage2_common import MUSESCORE_EXE, ArrangeError, NoteEvent
from stage2_grid import Slice

MINOR_QUALITIES = {"min", "m", "minor", "min7", "m7", "min6", "m6",
                   "minMaj7", "mMaj7", "min9", "m9"}
# dim 不計入小調時長(減和弦不決定調性;v1 从簡,註明於此)


def estimate_key(slices: list[Slice]) -> tuple[str, str, float]:
    """調號簡單估計(§8):時長加權最常見 root = 主音;minor 時長 >50% → 小調。

    回傳 (tonic 名, mode, minor 時長占比)。仅吃真实和弦段(N/X 不計)。
    tie → 字典序(确定性)。
    """
    dur_by_root: dict[str, float] = {}
    minor_dur = total = 0.0
    for sl in slices:
        if sl.parsed is None:
            continue
        d = max(sl.end_s - sl.start_s, 0.0)
        dur_by_root[sl.parsed.root_name] = dur_by_root.get(sl.parsed.root_name, 0.0) + d
        total += d
        if sl.parsed.quality in MINOR_QUALITIES:
            minor_dur += d
    if not dur_by_root:
        raise ArrangeError("無任何和弦段,无法估計調號")
    tonic = min(dur_by_root.items(), key=lambda kv: (-kv[1], kv[0]))[0]
    mode = "minor" if total > 0 and minor_dur / total > 0.5 else "major"
    return tonic, mode, (minor_dur / total if total else 0.0)


def parse_key_signature(text: str) -> tuple[str, str]:
    """--key-signature 解析:"G#m"/"G#min"/"G#minor" → ("G#","minor");
    "G#"/"Gb"/"G#maj" → ("G#","major")。"""
    m = re.fullmatch(r"([A-G][#b]?)(m(?:in(?:or)?)?|M(?:aj(?:or)?)?)?", text.strip())
    if not m:
        raise ArrangeError(f"无法解析 --key-signature:{text!r}(例:G#m、Cb、Am)")
    root, suffix = m.group(1), (m.group(2) or "")
    key_sig_roots = {**ROOTS, "Cb": 11}
    if root not in key_sig_roots:
        raise ArrangeError(f"--key-signature 根音不在 17 名表内:{root!r}")
    mode = "minor" if suffix[:1] == "m" else "major"   # 小写 m* = minor;M*/無 = major
    return root, mode


def spell_midi(root_name: str, semi: int, lstep: int, midi: int) -> tuple[str, int, int]:
    """MIDI → (step, alter, octave),拼法沿用 BTC 升降名(§8,v1 不做 key-aware 重拼)。

    字母 = 根音字母 + lstep;變音 = 目標 pc 与字母自然 pc 之差(映射到 [-6,5])。
    """
    rletter = root_name[0]
    letter = _LETTERS[(_LETTERS.index(rletter) + lstep) % 7]
    target_pc = (ROOTS[root_name] + semi) % 12
    v = (target_pc - _NAT_PC[letter]) % 12
    alter = v - 12 if v > 6 else v
    delta = midi - _NAT_PC[letter] - alter
    if delta % 12 != 0:
        raise ArrangeError(f"拼法 octave 非整數:{root_name}+{semi}@{midi}")
    return letter, alter, delta // 12 - 1


def build_score(events: list[NoteEvent], n_score_measures: int, ts: int,
                bpm: float, tonic: str, mode: str):
    """NoteEvent → music21 Score(大譜表,§8)。

    結構(實測 §8.1 補充):Score 直接含 PartStaff×2(各帶 Piano instrument)
    + StaffGroup;Part 包 PartStaff 會触發 makeNotation 异常(v10.5.2 実測)。
    每小節一 Measure(per staff);gap 填明示 Rest(校訂可視)。
    """
    from music21 import (clef, instrument, key, layout, meter, note,  # type: ignore
                         pitch, stream, tempo)
    from music21.chord import Chord  # type: ignore  (music21 10:Chord 在 music21.chord)

    try:
        key_obj = key.Key(tonic, mode)
    except Exception:
        key_obj = key.Key(tonic.lower(), mode)
    score = stream.Score()
    s_t = stream.PartStaff(partName="Piano")
    s_b = stream.PartStaff(partName="Piano")
    s_t.append(instrument.Piano())
    s_b.append(instrument.Piano())
    rh_events = [e for e in events if e.staff == "RH"]
    lh_events = [e for e in events if e.staff == "LH"]

    def mk_pitch(e: list[NoteEvent]) -> pitch.Pitch:
        if e[0].spelling is not None:
            st, al, oc = e[0].spelling
            # music21 10 陷阱(實測):Pitch constructor 没有 `alter` 參數——
            # `alter=` 会被 **keywords 静默吞掉(音高降 1 半音都不報錯);
            # 必须用 `accidental=`。`.alter` property 亦无 setter。
            return pitch.Pitch(step=st, accidental=al, octave=oc)
        return pitch.Pitch(midi=e[0].midi)

    def fill(m, evs, lo, hi):
        """把 [lo,hi) beat 内的事件填进小節(已裁剪;gap → 明示 Rest)。"""
        cur = lo
        by_onset: dict[float, list[NoteEvent]] = {}
        for e in evs:
            if e.onset < hi - 1e-9 and e.onset + e.dur > lo + 1e-9:
                by_onset.setdefault(e.onset, []).append(e)
        for onset in sorted(by_onset):
            grp = by_onset[onset]
            o = max(onset, lo)
            end = min(max(g.onset + g.dur for g in grp), hi)
            ql = end - o
            if o > cur + 1e-9:
                m.insert(o - lo, note.Rest(quarterLength=o - cur))
            if ql > 1e-9:
                midis = sorted({g.midi for g in grp})
                by_midi = {g.midi: g for g in grp}
                if len(midis) == 1:
                    m.insert(o - lo, note.Note(
                        pitch=mk_pitch([by_midi[midis[0]]]), quarterLength=ql))
                else:
                    m.insert(o - lo, Chord(
                        [mk_pitch([by_midi[x]]) for x in midis], quarterLength=ql))
                cur = max(cur, end)
            else:
                cur = max(cur, o)
        if cur < hi - 1e-9:
            m.insert(cur - lo, note.Rest(quarterLength=hi - cur))

    for k in range(n_score_measures):
        lo, hi = k * ts, (k + 1) * ts
        m_t = stream.Measure(number=k + 1)
        m_b = stream.Measure(number=k + 1)
        if k == 0:
            m_t.insert(0, clef.TrebleClef())
            m_t.insert(0, meter.TimeSignature(f"{ts}/4"))
            m_t.insert(0, key_obj)
            m_t.insert(0, tempo.MetronomeMark(number=bpm))
            m_b.insert(0, clef.BassClef())
        fill(m_t, rh_events, lo, hi)
        fill(m_b, lh_events, lo, hi)
        s_t.append(m_t)
        s_b.append(m_b)

    score.insert(0, layout.StaffGroup([s_t, s_b], name="Piano"))
    score.insert(0, s_b)
    score.insert(0, s_t)
    return score


def export_musescore_pdf(musicxml_path: Path, pdf_path: Path,
                         timeout_s: int = 300) -> dict:
    """MuseScore 4 CLI → PDF(§8;converter mode,實測 §8.1)。回傳狀態 dict。

    MuseScore 未安装 → skipped(不阻塞 MIDI/MusicXML 產出,§8)。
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
        return {"ok": False, "error": err}
    size = pdf_path.stat().st_size
    head = pdf_path.read_bytes()[:5]
    ok = r.returncode == 0 and size > 10 * 1024 and head == b"%PDF-"
    return {"ok": ok, "exit": r.returncode, "size": size,
            "error": "" if ok else f"exit={r.returncode} size={size} head={head!r}"}


# ---------------------------------------------------------------------------
# Round-trip 驗證(§12.7;獨立於写出路徑)
# ---------------------------------------------------------------------------
def canonical_counter(events: list[NoteEvent]) -> Counter:
    return Counter((round(e.onset, 2), e.midi, round(e.dur, 2)) for e in events)


def canonical_staff_counter(events: list[NoteEvent]) -> Counter:
    return Counter((e.staff, round(e.onset, 2), e.midi, round(e.dur, 2)) for e in events)


def roundtrip_midi(mid_path: Path, events: list[NoteEvent], bpm: float) -> dict:
    """寫出的 .mid → pretty_midi 重讀 → (onset_beats, pitch, dur_beats) 重數-multiset 相等?"""
    import pretty_midi
    want = canonical_counter(events)
    pm = pretty_midi.PrettyMIDI(str(mid_path))
    got = Counter((round(nt.start * bpm / 60.0, 2), nt.pitch, round((nt.end - nt.start) * bpm / 60.0, 2))
                  for inst in pm.instruments for nt in inst.notes)
    return {"ok": got == want, "n_want": sum(want.values()), "n_got": sum(got.values()),
            "diff": "" if got == want else str(list((want - got).items())[:5])}


def roundtrip_musicxml(xml_path: Path, events: list[NoteEvent]) -> dict:
    """寫出的 .musicxml → music21 重解析 → (staff, onset_beats, pitch.midi, quarterLength) multiset 相等?"""
    from music21 import converter  # type: ignore
    want = canonical_staff_counter(events)
    s = converter.parse(str(xml_path))
    got: Counter = Counter()
    parts = list(s.parts)
    if len(parts) >= 2:
        for p_idx, part in enumerate(parts[:2]):
            staff = "RH" if p_idx == 0 else "LH"
            for el in part.recurse().notes:
                onset = round(float(el.getOffsetInHierarchy(part)), 2)
                ql = round(float(el.quarterLength), 2)
                if el.isChord:
                    for p in el.pitches:
                        got[(staff, onset, p.midi, ql)] += 1
                else:
                    got[(staff, onset, el.pitch.midi, ql)] += 1
    else:
        for el in s.recurse().notes:
            onset = round(float(el.getOffsetInHierarchy(s)), 2)
            ql = round(float(el.quarterLength), 2)
            if el.isChord:
                for p in el.pitches:
                    got[("RH", onset, p.midi, ql)] += 1
            else:
                got[("RH", onset, el.pitch.midi, ql)] += 1
    return {"ok": got == want, "n_want": sum(want.values()), "n_got": sum(got.values()),
            "diff": "" if got == want else str(list((want - got).items())[:5])}
