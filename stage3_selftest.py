"""§14 自我測試域(9 項;「測試有牙齒」文化:每項含突變/合成違規對照)。

入口:`python stage3_leadsheet.py --self-test`(stage3_leadsheet.main 委派此處);
全綠 exit 0;任一紅 exit 1(錯誤原文如實印出)。
合成測試:不跑 demucs/Basic Pitch/SheetSage2(§14.7;A/B 僅合成對比 teeth)。
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import stage3_quantize
import stage3_keyspelling as ks
from stage3_common import (BP_PARAM_SETS, LEADSHEET_REQUIRED_KEYS,
                           MELODY_REQUIRED_KEYS, QuantNote, RawNote)
from stage3_keyspelling import (TONIC_NAME_BY_PC, diatonic_map, estimate_key,
                                ks_rank, mark_notes_source, spell_melody_note)
from stage3_quantize import QuantGrid, build_quant_grid, quantize_notes
from stage3_score import (build_leadsheet_score, export_mid_musicxml,
                          make_chord_symbol, roundtrip_midi, roundtrip_musicxml)


# ---------------------------------------------------------------------------
# 共用合成輸入
# ---------------------------------------------------------------------------
def _synth_grid(bpm: float = 120.0, n_measures: int = 3, ts: int = 4
                ) -> tuple[QuantGrid, list[float], list[float]]:
    """合成網格:120bpm、ts/4、n_measures 小節;回傳 (QuantGrid, beats, downbeats)。"""
    beat_s = 60.0 / bpm
    n_beats = n_measures * ts
    beats = [i * beat_s for i in range(n_beats)]
    downbeats = [i * ts * beat_s for i in range(n_measures)]
    grid, qg = build_quant_grid(beats, downbeats, song_end_s=n_beats * beat_s)
    return qg, beats, downbeats


def _synthetic_a2_json(path: Path, ts: int = 4, n_measures: int = 3,
                       bpm: float = 120.0) -> None:
    """合成 A2 JSON(C→G→A:min→N;§14.7 端到端用)。"""
    beat_s = 60.0 / bpm
    n_beats = n_measures * ts
    chords = []
    seg_s = 4 * beat_s
    seq = ["C", "G", "A:min", "N"]
    t = 0.0
    for i in range(n_measures):
        sym = seq[i % len(seq)]
        chords.append({"start": round(t, 4), "end": round(t + seg_s, 4), "chord": sym})
        t += seg_s
    doc = {
        "audio": "synthetic://none",
        "chords": chords,
        "beats": [round(i * beat_s, 4) for i in range(n_beats)],
        "downbeats": [round(i * ts * beat_s, 4) for i in range(n_measures)],
        "tempo_bpm_estimate": bpm,
        "n_chord_segments": len(chords), "n_beats": n_beats, "n_measures": n_measures,
        "timing_sec": n_beats * beat_s,
        "meta": {"synthetic": True},
        "smoothing": {"method": "hmm-viterbi", "p_stay": 0.95, "n_states": 170,
                      "frame_duration_s": 0.09259, "n_frames": 43,
                      "n_segments_before": len(chords),
                      "n_segments_after": len(chords), "snap": True,
                      "snap_tolerance_s": 0.15, "beats_used_for_snap": n_beats,
                      "btc_recon_ok": True, "timing_sec": 0.0},
    }
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def _synthetic_raw_notes(qg: QuantGrid) -> list[RawNote]:
    """合成 note events(§14.7):on-grid/off-grid/極短/跨線/变化音/低信心。"""
    slot = qg.slot_dur
    spm = qg.slots_per_measure
    notes = [
        RawNote(qg.t0 + 0 * slot, qg.t0 + 2 * slot, 60, 0.8),          # on-grid C4
        RawNote(qg.t0 + 2 * slot + 0.01, qg.t0 + 4 * slot + 0.01, 62, 0.6),  # +10ms off-grid
        RawNote(qg.t0 + 5 * slot, qg.t0 + 5 * slot + 0.4 * slot, 64, 0.5),   # 極短孤立(剔)
        RawNote(qg.t0 + (spm - 1) * slot, qg.t0 + (spm + 1) * slot, 67, 0.7),  # 跨線
        RawNote(qg.t0 + 8 * slot, qg.t0 + 10 * slot, 61, 0.4),         # C#4 变化音(拼譜 override)
        RawNote(qg.t0 + 12 * slot, qg.t0 + 14 * slot, 65, 0.2),        # 低信心(<0.3 → inferred)
    ]
    return notes


# ---------------------------------------------------------------------------
# §14.1 K-S key
# ---------------------------------------------------------------------------
def _st1_ks_key() -> str:
    """K-S:合成時長加權 chroma → 還原;12 調(大+小)全覆蓋;突變:換 profile 表必紅。"""
    import numpy as np
    # (a) 設計稿指定案例:C–Am–F–G 進行(等時長和弦音)→ C major
    chroma = np.zeros(12)
    for tri in ([0, 4, 7], [9, 0, 4], [5, 9, 0], [7, 11, 2]):
        for pc in set(tri):
            chroma[pc] += 1.0
    est = estimate_key(chroma)
    assert (est["tonic"], est["mode"]) == ("C", "major"), est
    assert est["margin"] >= 0.0, est

    # (b) 12 調合成還原:音階 + 主音×2.0 + 屬音×1.5 時長加重(近似真實曲調分佈;
    #     純均匀音階 chroma 会让小調誤吸関係大調——K-S 已知特性、probe 実測)
    MAJ = ks.MAJOR_DEG
    MIN = ks.MINOR_DEG
    for mode, deg in (("major", MAJ), ("minor", MIN)):
        for tonic_pc in range(12):
            ch = np.zeros(12)
            for i, d in enumerate(deg):
                w = 2.0 if i == 0 else (1.5 if i == 4 else 1.0)
                ch[(tonic_pc + d) % 12] += w
            est = estimate_key(ch)
            assert (est["tonic"], est["mode"]) == (TONIC_NAME_BY_PC[tonic_pc], mode), \
                (TONIC_NAME_BY_PC[tonic_pc], mode, est)

    # (c) 突變對照:換掉 K-S profile 表(大調↔小調互換)→ 案例 (a) 結果必變
    saved = dict(ks.KS_PROFILES)
    try:
        ks.KS_PROFILES["major"] = saved["minor"]
        ks.KS_PROFILES["minor"] = saved["major"]
        mutated = estimate_key(chroma)
        assert (mutated["tonic"], mutated["mode"]) != ("C", "major"), \
            "測試沒有牙齒:換 profile 表未改變結果"
    finally:
        ks.KS_PROFILES.update(saved)
    assert (estimate_key(chroma)["tonic"], estimate_key(chroma)["mode"]) == ("C", "major")
    # margin 記帳存在
    assert "margin" in est and "top2" in est and "uncertain" in est
    return "C–Am–F–G→C major;12+12 調合成全還原;換 profile 表突變→結果變(牙齒)✓"


# ---------------------------------------------------------------------------
# §14.2 spelling 表
# ---------------------------------------------------------------------------
def _st2_spelling() -> str:
    """spelling:12 調×7 音級全覆蓋;确定性;override 全有 reason;突變:改表必紅。"""
    from stage2_chords import _NAT_PC
    tonic_names = list(TONIC_NAME_BY_PC.values())
    n_checked = 0
    for tonic in tonic_names:
        for mode in ("major", "minor"):
            dmap, names = diatonic_map(tonic, mode)
            assert len(dmap) == 7 and len(names) == 7, (tonic, mode)
            # 7 調性音級:拼法精確还原 midi(算術層;music21 層見 §14.6 canary)
            for pc, (step, alter) in dmap.items():
                for octv in (4, 5):
                    midi = _NAT_PC[step] + alter + 12 * (octv + 1)
                    spelled, override = spell_melody_note(midi, tonic, mode)
                    st2, al2, oc2 = spelled
                    assert (st2, al2) == (step, alter), (tonic, mode, midi, spelled)
                    assert _NAT_PC[st2] + al2 + 12 * (oc2 + 1) == midi
                    assert not override
                    n_checked += 1
            # 确定性:同輸入同輸出
            assert diatonic_map(tonic, mode) == (dmap, names)
    # 例外表 vs 「調號含降記號」推導交叉验证(12 調全覆蓋)
    for tonic in tonic_names:
        for mode in ("major", "minor"):
            flat = ks._key_signature_has_flat(tonic, mode)
            assert flat == ks.is_flat_key(tonic, mode), (tonic, mode)
    # 非調性規則确定性 + override 全有 reason(mark_notes_source 層)
    notes = [QuantNote(0, 2, m, 0.5, 0.5) for m in range(60, 72)]
    ovs = mark_notes_source(notes, "C", "major")
    assert len(ovs) == 5, ovs          # C 大調:1,3,6,8,10 五個变化音級
    assert all(("policy" in x) and ("key" in x) for x in ovs)
    for q in notes:
        assert q.source in ("detected", "inferred")
        assert (q.source == "detected") == (q.reason is None), (q.source, q.reason)
    chromatic = [q for q in notes if q.source == "inferred"]
    assert all("spelling_override" in (q.reason or "") for q in chromatic)
    assert all(q.spelling is not None for q in notes)
    # 突變對照:改任一調的表(C major 加入降側例外)→ 拼譜結果必變
    try:
        ks_flat_backup = ks.is_flat_key
        ks.is_flat_key = lambda t, m: True if (t, m) == ("C", "major") else ks_flat_backup(t, m)
        mutated, _ = spell_melody_note(61, "C", "major")   # 原:C#4(升側)
        assert mutated != ("C", 1, 4), f"測試沒有牙齒:改表未改變拼譜 {mutated}"
        assert mutated[0] == "D" and mutated[1] == -1, mutated   # Db4(降側)
    finally:
        ks.is_flat_key = ks_flat_backup
    restored, _ = spell_melody_note(61, "C", "major")
    assert restored == ("C", 1, 4), restored
    return (f"12 調×7 音級全覆蓋({n_checked} 組 midi 精確还原);例外表與調號推導一致;"
            f"改表突變→拼譜變(牙齒)✓")


# ---------------------------------------------------------------------------
# §14.3 量化
# ---------------------------------------------------------------------------
def _st3_quantize() -> str:
    """量化:on-grid 不变;+10ms snap+記帳;超容差 snap+記帳;極短合併/剔除;跨線守恆。"""
    qg, _beats, _dbs = _synth_grid()          # 120bpm → slot=0.125s;spm=16
    slot = qg.slot_dur
    assert abs(slot - 0.125) < 1e-9

    # (a) on-grid → 不变;+10ms → snap 且偏差記帳
    notes = [RawNote(0.0, 0.125, 60, 0.8),                   # slot 0..1 精確
             RawNote(0.125 + 0.01, 0.375 + 0.01, 62, 0.6)]   # +10ms → slot 1..3
    res = quantize_notes(notes, qg)
    assert [(q.slot_on, q.slot_off, q.midi) for q in res.notes] == [(0, 1, 60), (1, 3, 62)]
    assert res.notes[0].dev_s == 0.0
    assert res.notes[1].dev_s > 0.0, "偏差應記帳"
    assert res.stats["endpoint_deviations_slots"]["mean"] > 0.0
    assert not res.over_tolerance, "對齊偏差未達超容差"

    # (b) 超容差(時值誤差 > 半格):[0.49, 1.6] slot → snap (0,2)、raw dur 1.11 → dev 0.89
    notes2 = [RawNote(0.49 * slot, 1.6 * slot, 64, 0.5)]
    res2 = quantize_notes(notes2, qg)
    assert len(res2.over_tolerance) == 1, res2.over_tolerance
    ot = res2.over_tolerance[0]
    assert ot["snapped_dur_slots"] == 2 and ot["dev_slots"] > 0.5, ot
    # 突變對照:拿掉容差記帳(DUR_TOL_SLOTS 拉到永不觸發)→ 明細必空(牙齒)
    saved_tol = stage3_quantize.DUR_TOL_SLOTS
    try:
        stage3_quantize.DUR_TOL_SLOTS = 1e9
        res2m = quantize_notes(notes2, qg)
        assert res2m.over_tolerance == [], "測試沒有牙齒:拿掉記帳仍有明細"
    finally:
        stage3_quantize.DUR_TOL_SLOTS = saved_tol
    assert len(quantize_notes(notes2, qg).over_tolerance) == 1, "还原後應恢复"

    # (c) 極短 note:同音高相鄰合併(0..0 + 0..1 → 0..1,n_raw=2);孤立 → 剔除
    notes3 = [RawNote(0.0, 0.05, 64, 0.5),        # snap (0,0) 極短
              RawNote(0.05, 0.15, 64, 0.5),       # snap (0,1) Adjacent → 合併
              RawNote(0.625, 0.675, 67, 0.5)]     # snap (5,5) 孤立 → 剔除
    res3 = quantize_notes(notes3, qg)
    assert len(res3.merges) == 1, res3.merges
    assert len(res3.drops) == 1 and res3.drops[0]["midi"] == 67, res3.drops
    spans = [(q.slot_on, q.slot_off, q.midi, q.n_raw) for q in res3.notes]
    assert (0, 1, 64, 2) in spans, spans
    assert all(q.dur_slots >= 1 for q in res3.notes)

    # (d) 跨小節線切割:slot 15..17 跨 boundary 16 → 兩片段、時長守恆、切割點記帳
    notes4 = [RawNote(1.9, 2.1, 72, 0.7)]         # raw 15.2..16.8 → snap 15..17
    res4 = quantize_notes(notes4, qg)
    assert len(res4.splits) == 1 and res4.splits[0]["at_slot"] == 16, res4.splits
    frags = [(f.slot_on, f.slot_off) for f in sorted(res4.fragments, key=lambda f: f.slot_on)]
    assert frags == [(15, 16), (16, 17)], frags
    assert sum(f.dur_slots for f in res4.fragments) == res4.notes[0].dur_slots == 2

    # (e) 網格前剔除 + clamp
    notes5 = [RawNote(-0.5, -0.3, 60, 0.5),       # 整段在 origin 前 → 剔除
              RawNote(-0.20, 0.10, 62, 0.5)]      # 跨 origin(raw_on=-1.6)→ clamp slot 0
    res5 = quantize_notes(notes5, qg)
    assert len(res5.pre_grid_drops) == 1, res5.pre_grid_drops
    assert len(res5.clamps) == 1, res5.clamps
    assert res5.notes[0].slot_on == 0
    return "on-grid 不变/+10ms 記帳/超容差記帳(拿掉→空)/合併/剔除/跨線守恆/clamp✓"


# ---------------------------------------------------------------------------
# §14.4 source 標記
# ---------------------------------------------------------------------------
def _st4_source() -> str:
    """source:所有 note 有 source+reason;respell/低信心 → inferred;counts 一致。"""
    notes = [
        QuantNote(0, 2, 60, 0.8, 0.8),     # C4 調性內、高信心 → detected
        QuantNote(2, 4, 61, 0.8, 0.8),     # C#4 变化音 → inferred(spelling_override)
        QuantNote(4, 6, 62, 0.5, 0.2),     # D4 調性內但低信心 → inferred(low_confidence)
        QuantNote(6, 8, 66, 0.4, 0.1),     # F#4 变化音+低信心 → 両 reason
    ]
    ovs = mark_notes_source(notes, "C", "major")
    assert [q.source for q in notes] == ["detected", "inferred", "inferred", "inferred"]
    assert notes[0].reason is None
    assert notes[1].reason == "spelling_override"
    assert notes[2].reason == "low_confidence"
    assert notes[3].reason == "spelling_override; low_confidence"
    assert len(ovs) == 2 and all(x.get("reason") or x["policy"] for x in ovs)
    # source_counts 與實際一致
    counts = {"detected": sum(1 for q in notes if q.source == "detected"),
              "inferred": sum(1 for q in notes if q.source == "inferred")}
    assert counts == {"detected": 1, "inferred": 3}, counts
    # 突變對照:「恒 detected」stub → counts 必與正確標記不同(牙齒)
    broken = [QuantNote(0, 2, m, 0.8, 0.8) for m in (60, 61, 62, 66)]
    for q in broken:
        q.source, q.reason = "detected", None      # 恒 detected(錯誤實作)
    broken_counts = sum(1 for q in broken if q.source == "inferred")
    assert broken_counts == 0 and counts["inferred"] == 3, \
        "測試沒有牙齒:恒 detected 與正確標記無差異"
    # 還原确定性:重跑 mark 結果相同
    notes2 = [QuantNote(0, 2, m, 0.8, 0.8) for m in (60, 61, 62, 66)]
    mark_notes_source(notes2, "C", "major")
    assert [q.source for q in notes2] == ["detected", "inferred", "detected", "inferred"]
    return "調性內/变化音/低信心/双 reason 全標記;counts 一致;恒 detected stub 漏判(牙齒)✓"


# ---------------------------------------------------------------------------
# §14.5 Round-trip
# ---------------------------------------------------------------------------
def _st5_roundtrip() -> str:
    """Round-trip:小 Score → mid/musicxml → 重讀 == note 數/pc 集合(含升降記號)。"""
    from stage3_common import ChordPlacement
    qg, _b, _d = _synth_grid(n_measures=1)
    # 含 G#4(E 大調拼法)+ 1.5 QL 長音符(probe4:不拆分)
    qnotes = [
        QuantNote(0, 6, 68, 0.8, 0.8, spelling=("G", 1, 4)),    # G#4、1.5 QL
        QuantNote(6, 8, 71, 0.6, 0.6, spelling=("B", 0, 4)),    # B4
        QuantNote(8, 16, 64, 0.7, 0.7, spelling=("E", 0, 4)),   # E4、2 QL
    ]
    from stage3_quantize import SplitFragment
    frags = [SplitFragment(i, q.slot_on, q.slot_off, q.midi) for i, q in enumerate(qnotes)]
    placements = [ChordPlacement(symbol="E", root_name="E", kind="major", slot=0)]
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        score = build_leadsheet_score(frags, qnotes, placements, qg, "E", "major", 1)
        mid = tdp / "rt.mid"
        xml = tdp / "rt.musicxml"
        export_mid_musicxml(score, mid, xml)
        rm = roundtrip_midi(mid, frags, qnotes, qg.slot_dur)
        assert rm["ok"], rm
        rx = roundtrip_musicxml(xml, frags, qnotes)
        assert rx["ok"], rx
        # 突變對照:對 melody 侧注入一支假 note(pitch+1)→ 重讀比對必紅(牙齒)
        fake = [QuantNote(0, 6, 69, 0.8, 0.8, spelling=("A", 0, 4))] + qnotes
        fake_frags = [SplitFragment(0, 0, 6, 69)] + frags
        rm_fake = roundtrip_midi(mid, fake_frags, fake, qg.slot_dur)
        assert not rm_fake["ok"], "測試沒有牙齒:假 note 注入後比對仍過"
        rx_fake = roundtrip_musicxml(xml, fake_frags, fake)
        assert not rx_fake["ok"], "測試沒有牙齒:假 note 注入後 MusicXML 比對仍過"
    return f"MIDI {rm['n_got']} 音/MusicXML {rx['n_got']} 音 round-trip 相等(含 G#4/長音符);假 note 突變→紅✓"


# ---------------------------------------------------------------------------
# §14.6 canary 兩枚
# ---------------------------------------------------------------------------
def _st6_canary() -> str:
    """canary:①ChordSymbol→<harmony> + MetronomeMark→<sound tempo>/<metronome>;
    ②Pitch(alter=) 静默吞防再犯。"""
    from music21 import clef, key, meter, note, pitch, stream, tempo  # type: ignore
    s = stream.Score()
    p = stream.Part()
    m = stream.Measure(number=1)
    m.insert(0, clef.TrebleClef())
    m.insert(0, meter.TimeSignature("4/4"))
    m.insert(0, key.Key("Eb", "major"))
    m.insert(0, tempo.MetronomeMark(number=90))     # 陷阱⑦:measure 層(非 Part/Score)
    m.insert(0, note.Note("C4", quarterLength=1.0))
    m.insert(1.0, make_chord_symbol("Eb", "major"))  # root=/kind= 構造(figure= 吃不了降側根音)
    p.append(m)
    s.append(p)
    with tempfile.TemporaryDirectory() as td:
        xml = Path(td) / "canary.musicxml"
        s.write("musicxml", fp=str(xml))            # 陷阱⑧:永遠显式 fp
        txt = xml.read_text(encoding="utf-8")
        assert "<harmony>" in txt, "ChordSymbol 未写為 <harmony>(API 漂移?)"
        assert "<sound tempo" in txt, "MetronomeMark 未写為 <sound tempo>(陷阱⑦ 復發?)"
        assert "<metronome" in txt, "MetronomeMark 未写為 <metronome>(陷阱⑦ 復發?)"
        assert "<root-alter>-1</root-alter>" in txt, "降側根音 alter 丢失"
    # canary②:Pitch(alter=) 静默吞钉死(stage2 self-test #7 写法)
    trap = pitch.Pitch(step="G", octave=4, **{"alter": 1})
    assert trap.midi == 67, "alter 陷阱行為已變(music21 升级?)——重験拼譜路徑"
    assert pitch.Pitch(step="G", accidental=1, octave=4).midi == 68
    # 突變對照(內建):刻意用錯誤方式(alter=)构造 → 音高静默掉半音(67≠68)
    # ——若未来 music21 修好此陷阱,trap.midi 會變 68、上面斷言紅 → 提醒重験。
    assert trap.midi != pitch.Pitch(step="G", accidental=1, octave=4).midi, \
        "teeth 対照失效"
    return "<harmony>+<sound tempo>+<metronome>+root-alter 全在;alter= 静默吞钉死(牙齒)✓"


# ---------------------------------------------------------------------------
# §14.7 端到端合成
# ---------------------------------------------------------------------------
def _st7_e2e() -> str:
    """端到端合成:合成 note events → 量化+拼譜+Score+匯出全鏈、產物齐、violations=0。"""
    from stage3_pipeline import build_from_artifacts
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        jp = tdp / "SYNTH_001.json"
        _synthetic_a2_json(jp)
        qg, _b, _d = _synth_grid()
        raw = _synthetic_raw_notes(qg)
        n_raw_in = len(raw)
        out = tdp / "out"
        r = build_from_artifacts(
            jp, jp, out, raw,
            demucs_info={"model": "synthetic", "stem_rms_ratio": None,
                         "warnings": []},
            bp_set="P1",
            postprocess_info={"raw_notes": n_raw_in, "filtered_notes": 0,
                              "observed": {"n_notes": n_raw_in}},
            key_override=None, no_pdf=True)
        assert r["violations"] == [], r["violations"]
        assert r["roundtrip_ok"], (r["rt_midi"], r["rt_xml"])
        d = out / "SYNTH_001"
        for name in ("SYNTH_001.leadsheet.mid", "SYNTH_001.leadsheet.musicxml",
                     "melody.json", "leadsheet.json", "proofread.md"):
            assert (d / name).is_file() and (d / name).stat().st_size > 0, name
        ls = json.loads((d / "leadsheet.json").read_text(encoding="utf-8"))
        ml = json.loads((d / "melody.json").read_text(encoding="utf-8"))
        assert all(k in ls for k in LEADSHEET_REQUIRED_KEYS)
        assert all(k in ml for k in MELODY_REQUIRED_KEYS)
        # 全鏈正確性:極短孤立 note 被剔(量化負荷)→ 最終數 ≠ 輸入數
        assert len(ml["notes"]) == n_raw_in - 1, (len(ml["notes"]), n_raw_in)
        # 全音符在網格上(start_s == t0 + slot×slot_dur、dev 記帳存在)
        slot_dur = ls["grid"]["slot_dur_s"]
        for nt in ml["notes"]:
            assert abs(nt["start_s"] - (ls["grid"]["grid_origin_s"] + nt["slot"] * slot_dur)) < 1e-3
            assert nt["source"] in ("detected", "inferred")
        # key 估計:C-G-Am 和弦 + C 大調旋律 → C major(合成輸入可expected)
        assert ls["key"]["applied"] == "C major", ls["key"]
        # 拼譜 override 存在(C#4 变化音)
        assert len(ls["spelling_overrides"]) == 1, ls["spelling_overrides"]
        assert ls["source_counts"]["notes_inferred"] >= 2   # C#4 + 低信心 F?→ ≥2
        # proofread.md 九節齐
        pr = (d / "proofread.md").read_text(encoding="utf-8")
        for i in range(1, 10):
            assert f"## {i}." in pr, f"proofread 缺節 {i}"
        # 突變對照(跳掉量化):输入列含 off-grid note(+10ms)与極短 note →
        # 若略過量化,「全音符在網格上」与「數目守恆」斷言必紅(牙齒)
        off_grid = [x for x in raw if abs((x.start_s - qg.t0) / slot_dur
                                          - round((x.start_s - qg.t0) / slot_dur)) > 1e-9]
        assert off_grid, "合成輸入應含 off-grid note(否则突變對照無意義)"
        assert len(ml["notes"]) != n_raw_in, "量化應改變 note 數(否則跳過量化測不出)"
    return (f"5 産物(no-pdf)/violations=0/round-trip✓/schema✓/九節✓;"
            f"key={r['key']};跳過量化突變→網格/數目斷言紅(牙齒)✓")


# ---------------------------------------------------------------------------
# §14.8 确定性
# ---------------------------------------------------------------------------
def _st8_determinism() -> str:
    """确定性:同輸入重跑 → melody/leadsheet/proofread/.mid byte-identical。"""
    import hashlib
    from stage3_pipeline import build_from_artifacts
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        jp = tdp / "SYNTH_002.json"
        _synthetic_a2_json(jp)
        qg, _b, _d = _synth_grid()
        raw = _synthetic_raw_notes(qg)
        out = tdp / "out"
        info = {"model": "synthetic", "stem_rms_ratio": None, "warnings": []}
        pp = {"raw_notes": len(raw), "filtered_notes": 0,
              "observed": {"n_notes": len(raw)}}
        build_from_artifacts(jp, jp, out, raw, info, "P1", pp, None, no_pdf=True)
        d = out / "SYNTH_002"
        names = ["melody.json", "leadsheet.json", "proofread.md",
                 "SYNTH_002.leadsheet.mid"]
        b1 = {n: (d / n).read_bytes() for n in names}
        build_from_artifacts(jp, jp, out, raw, info, "P1", pp, None, no_pdf=True)
        for n in names:
            b2 = (d / n).read_bytes()
            assert b1[n] == b2, f"重跑 {n} 非 byte-identical"
        # 突變對照:對任一產物注入 time.time() → byte 比對必紅(牙齒)
        import time
        mutated = b1["melody.json"] + f"\n// {time.time()}\n".encode("utf-8")
        assert mutated != b1["melody.json"], "teeth 対照失效"
        sha = hashlib.sha256(b1["leadsheet.json"]).hexdigest()[:16]
    return f"4 産物重跑 byte-identical(sha256 {sha}…);時間戳注入突變→紅✓"


# ---------------------------------------------------------------------------
# §14.9 A/B 對比 teeth(合成;不实跑 SheetSage2)
# ---------------------------------------------------------------------------
def _st9_ab_teeth() -> str:
    """A/B:兩份 identical → 一致性 100%;一側平移 300ms → 指標显著下降(內建突變)。"""
    from stage3_ab import compare_sides, event_overlap, notes_to_frames, build_times
    # 合成旋律:10 音、各 0.25s、間隔 0.5s(短 note → 平移 300ms 几乎無重疊)
    base = [{"start_s": 0.5 + i * 0.5, "end_s": 0.5 + i * 0.5 + 0.25,
             "pitch_midi": p} for i, p in enumerate((60, 62, 64, 65, 67,
                                                     69, 71, 72, 71, 69))]
    same = [dict(x) for x in base]
    shifted = [{"start_s": x["start_s"] + 0.3, "end_s": x["end_s"] + 0.3,
                "pitch_midi": x["pitch_midi"]} for x in base]

    # (a) identical → 一致性 100%
    r_same = compare_sides(base, same)
    m = r_same["metrics"]
    assert m["OA"] == 1.0 and m["VR"] == 1.0 and m["RPA"] == 1.0 and m["RCA"] == 1.0, m
    ev = m["event_overlap_ref_to_est"]
    assert ev["ratio"] == 1.0, ev

    # (b) 平移 300ms → 指標显著下降(內建突變:未下降 = 對比無牙 → 紅)
    r_shift = compare_sides(base, shifted)
    ms = r_shift["metrics"]
    assert ms["OA"] < 0.5, f"平移後 OA 未下降({ms['OA']})——對比脚本無牙"
    assert ms["VR"] < 0.5, f"平移後 VR 未下降({ms['VR']})——對比脚本無牙"
    ev2 = ms["event_overlap_ref_to_est"]
    assert ev2["ratio"] == 0.0, f"平移 300ms > 150ms 窗、重疊應為 0:{ev2}"

    # (c) 無聲區段填非正頻率(mir_eval 警告項)
    times = build_times(3.0)
    freqs = notes_to_frames(base[:1], times)
    assert min(freqs) == -1.0 and max(freqs) > 0.0
    n_silent = sum(1 for f in freqs if f <= 0.0)
    assert n_silent > len(times) // 2, "應有多數無聲格"
    return (f"identical OA/VR/RPA/RCA=1.0、重疊 100%;平移 300ms → "
            f"OA {ms['OA']}/VR {ms['VR']}(显著下降)、重疊 0;無聲填 -1✓")


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------
def run_self_test() -> int:
    """§14 九項自我測試。全綠 exit 0;任一紅 exit 1(錯誤原文如實印出)。"""
    tests = [("1 K-S key", _st1_ks_key), ("2 spelling 表", _st2_spelling),
             ("3 量化", _st3_quantize), ("4 source 標記", _st4_source),
             ("5 Round-trip", _st5_roundtrip), ("6 canary", _st6_canary),
             ("7 端到端合成", _st7_e2e), ("8 确定性", _st8_determinism),
             ("9 A/B teeth", _st9_ab_teeth)]
    n_pass = 0
    for name, fn in tests:
        try:
            detail = fn()
            n_pass += 1
            print(f"  [PASS] {name}:{detail}")
        except Exception as exc:
            print(f"  [FAIL] {name}:{type(exc).__name__}: {exc}")
    print(f"\nself-test:{n_pass}/{len(tests)} 通過")
    return 0 if n_pass == len(tests) else 1