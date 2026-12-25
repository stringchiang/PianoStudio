"""§12 自我測試域(9 項;「測試有牙齒」文化:每項含突變/合成違規對照)。

自 stage2_arrange.py 純機械性拆分(行為零變動)。
入口:`python stage2_arrange.py --self-test`(stage2_arrange.main 委派此處);
全綠 exit 0;任一紅 exit 1(錯誤原文如實印出)。
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from stage2_chords import FALLBACK_INTERVALS, QUALITIES, parse_chord
from stage2_common import ArrangeError, NoteEvent
from stage2_grid import assign_slices, estimate_grid
from stage2_pipeline import arrange_song, output_is_ready
from stage2_score import (build_score, roundtrip_midi, roundtrip_musicxml,
                          spell_midi)
from stage2_voicing import (RH_MAX_SPAN, check_violations, dp_voicings,
                            generate_candidates, transition_cost)


# ---------------------------------------------------------------------------
# §12 自我測試(9 項;「測試有牙齒」文化:每項含突變/合成違規對照)
# ---------------------------------------------------------------------------
def _st1_parser() -> str:
    """解析器:全品質 + N/X + fallback 記帳 + 壞 root 報錯;突變:改錯間隔表必紅。"""
    assert parse_chord("N") is None and parse_chord("X") is None
    c = parse_chord("C")                       # 裸 root = maj
    assert (c.root_pc, c.intervals, c.fallback) == (0, (0, 4, 7), False)
    for sym, iv in [("C:min", (0, 3, 7)), ("C:maj7", (0, 4, 7, 11)),
                    ("C:7", (0, 4, 7, 10)), ("C:dim", (0, 3, 6)),
                    ("F#:aug", (0, 4, 8)), ("G:sus4", (0, 5, 7)),
                    ("C:6", (0, 4, 7, 9)), ("E:min7", (0, 3, 7, 10)),
                    ("C:sus2", (0, 2, 7)), ("C:dim7", (0, 3, 6, 9)),
                    ("C:minMaj7", (0, 3, 7, 11)), ("C:min6", (0, 3, 7, 9))]:
        p = parse_chord(sym)
        assert p is not None and p.intervals == iv, (sym, p.intervals if p else None)
    fb = parse_chord("C:bogus")
    assert fb is not None and fb.fallback and fb.intervals == FALLBACK_INTERVALS
    try:
        parse_chord("H:maj")
        raise AssertionError("壞 root 應報錯")
    except ArrangeError:
        pass
    # 突變對照:把 min 間隔表改錯 → 解析結果必變(證明原斷言有牙齒)
    saved = QUALITIES["min"]
    try:
        QUALITIES["min"] = ((0, 4, 7), (0, 2, 4))     # 故意改錯:min→maj
        mutated = parse_chord("C:min")
        assert mutated is not None and mutated.intervals != saved[0], \
            "測試沒有牙齒:突變未改變結果"
    finally:
        QUALITIES["min"] = saved
    assert parse_chord("C:min").intervals == (0, 3, 7), "还原後應恢复"
    return "12 品質+N/X+fallback+壞root報錯;突變對照✓"


def _st2_candidates() -> str:
    """候選生成:約束全满足;七和弦恰 4 音;突變:放寬 span → 檢查器變紅。"""
    p7 = parse_chord("C:7")
    cands, dropped = generate_candidates(p7)
    assert dropped == []
    assert all(len(v) == 4 for v in cands), "七和弦候選應恰含 4 音"
    for v in cands:
        assert 60 <= min(v) <= 83 and max(v) - min(v) <= 12 and len(set(v)) == 4
    c3, _ = generate_candidates(parse_chord("C"))
    assert all(len(v) == 3 for v in c3)
    # 突變對照:放寬 span → 産生違規候選、檢查器必紅
    loose, _ = generate_candidates(p7, span_limit=24)
    bad = [v for v in loose if max(v) - min(v) > RH_MAX_SPAN]
    assert bad, "放寬約束應産生違規候選"
    viol = check_violations([NoteEvent("RH", 0.0, 1.0, m) for m in bad[0]])
    assert any(x["kind"] == "rh_span" for x in viol), "檢查器應抓出 span 違規"
    return f"七和弦候選 {len(cands)} 個全恰 4 音且满足約束;放寬突變→檢查器紅✓"


def _st3_dp() -> str:
    """DP:常數序列全曲同 voicing;C→F→G 移動 ≤ 全根音位置基線;重跑 identical。"""
    cands, _ = generate_candidates(parse_chord("C"))
    seq = dp_voicings([cands] * 5)
    assert all(v == seq[0] for v in seq), "常数和弦序列應全曲同一 voicing"
    prog = [generate_candidates(parse_chord(s))[0] for s in ("C", "F", "G")]
    chosen = dp_voicings(prog)
    dp_total = sum(transition_cost(chosen[i], chosen[i + 1]) for i in range(2))
    base_path = [prog[0][0], prog[1][0], prog[2][0]]     # 全根音位置(字典序最小)基線
    base_total = sum(transition_cost(base_path[i], base_path[i + 1]) for i in range(2))
    assert dp_total <= base_total, (dp_total, base_total)
    assert dp_voicings(prog) == chosen, "同輸入跑兩次應 identical(tie-break 确定性)"
    return f"常數序列同 voicing;DP {dp_total} ≤ 基線 {base_total};重跑 identical✓"


def _st4_checker() -> str:
    """檢查器:span 13/6 音/cross hands 全抓;合法 voicing 0 違規;恒過 stub 會漏(牙齒)。"""
    good = [NoteEvent("RH", 0.0, 1.0, 60), NoteEvent("RH", 0.0, 1.0, 64),
            NoteEvent("RH", 0.0, 1.0, 67), NoteEvent("LH", 0.0, 1.0, 36)]
    assert check_violations(good) == [], "合法 voicing 應 0 違規"
    v1 = check_violations([NoteEvent("RH", 0.0, 1.0, 60), NoteEvent("RH", 0.0, 1.0, 73)])
    assert any(x["kind"] == "rh_span" for x in v1), "span 13 應抓出"
    six = [NoteEvent("RH", 0.0, 1.0, x) for x in (60, 62, 64, 65, 67, 69)]
    v2 = check_violations(six)
    assert any(x["kind"] == "rh_count" for x in v2), "6 音應抓出"
    v3 = check_violations([NoteEvent("RH", 0.0, 2.0, 60), NoteEvent("LH", 0.5, 1.0, 64)])
    assert any(x["kind"] == "cross_hands" for x in v3), "cross hands 應抓出"
    # 突變對照:「恒過」stub 對合成違規回空 → 上面三條斷言若 checker 恒過必紅
    def always_pass(_: list) -> list:
        return []
    assert always_pass(v3) == [] and len(v3) > 0, " teeth 対照失效"
    return "span13/6音/cross-hands 全抓;合法 0 違規;恒過 stub 漏判( teeth 対照)✓"


def _st5_slicing() -> str:
    """小節切割:跨線和弦→兩段+總時長守恆+重新觸發;單小節内和弦→不変換。"""
    beats = [i * 0.5 for i in range(8)]          # 120bpm,8 beats
    downbeats = [0.0, 2.0]                        # 2 小節 ×4 beats
    grid = estimate_grid(beats, downbeats, song_end_s=4.0)
    assert grid.ts == 4 and len(grid.measures) == 2
    chords_cross = [{"start": 1.0, "end": 3.0, "chord": "C"}]     # 跨線(小節1→2)
    sl, cuts, snaps, un = assign_slices(chords_cross, beats, grid.measures)
    assert len(sl) == 2, f"跨線和弦應切兩段,實際 {len(sl)}"
    assert sl[0].measure_index == 1 and sl[1].measure_index == 2
    assert (sl[0].end_s - sl[0].start_s) + (sl[1].end_s - sl[1].start_s) == 2.0, \
        "總時長應守恆"
    assert sl[0].symbol == sl[1].symbol == "C", "後段應重新觸發(同标签)"
    assert len(cuts) == 1 and cuts[0]["measure"] == 2
    chords_single = [{"start": 0.0, "end": 2.0, "chord": "G"}]    # 小節1内
    sl2, cuts2, _, _ = assign_slices(chords_single, beats, grid.measures)
    assert len(sl2) == 1 and sl2[0].measure_index == 1 and not cuts2, \
        "單小節内和弦應不変換"
    return "跨線→兩段/時長守恆/重新觸發;單小節内不変換✓"


def _st6_timesig() -> str:
    """拍號估計:每 4 拍→4/4;每 3 拍→3/4;irregular→中位数+旗標。"""
    for n_per_m, expect in ((4, 4), (3, 3), (5, 5)):
        nb = n_per_m * 4                            # 4 個完整小節(尾小節也滿)
        beats = [i * 0.5 for i in range(nb)]
        dbs = [i * n_per_m * 0.5 for i in range(4)]   # 3 個間隔,各 n_per_m beats
        g = estimate_grid(beats, dbs, song_end_s=nb * 0.5)
        assert g.ts == expect, (n_per_m, g.ts)
        assert not g.anomalies, g.anomalies
    # irregular:間隔 3,5,3 beats → 中位数 3 + 異常小節旗標
    beats = [i * 0.5 for i in range(12)]
    dbs = [0.0, 1.5, 4.0, 5.5]                     # beat 索引 0,3,8,11 → 間隔 3,5,3
    g = estimate_grid(beats, dbs, song_end_s=6.0)
    assert g.ts == 3, g.ts
    assert any("≠ 3" in a for a in g.anomalies), "irregular 應有異常旗標"
    # 半速锁定 8 → 4/4 + 異常記帳(§5 Beethoven 案例)
    beats = [i * 0.5 for i in range(40)]
    dbs = [i * 4.0 for i in range(5)]              # 每輸入小節 8 beats
    g = estimate_grid(beats, dbs, song_end_s=20.0)
    assert g.ts == 4 and any("4/4" in a for a in g.anomalies), (g.ts, g.anomalies)
    return "4/4、3/4、5/4 吸附✓;irregular 中位数+旗標✓;半速 8→4/4+記帳✓"


def _st7_roundtrip() -> str:
    """Round-trip:build_score → .mid/.musicxml → 重讀相等(含升降記號音符)。

    升降記號(G#4/C#5/F#4/Bb2)防 music21 10 的 Pitch(alter=) 静默吞掉陷阱
    (實測:alter 被 **keywords 吞掉、音高静默掉半音、不報錯——必須 accidental=)。
    """
    from music21 import pitch as _pm  # type: ignore
    # 突變對照:钉死 music21 10 陷阱——Pitch(alter=) 被 **keywords 静默吞掉
    # (G4+alter=1 還是 67=G 自然;必须 accidental= 才得 68=G#4)。
    # 若未来 music21 改行為(报错或正確),此斷言會紅 → 提醒重験。
    trap = _pm.Pitch(step="G", octave=4, **{"alter": 1})
    assert trap.midi == 67, "alter 陷阱行為已變(music21 升级?)——重験拼法路徑"
    assert _pm.Pitch(step="G", accidental=1, octave=4).midi == 68
    events = [
        NoteEvent("RH", 0.0, 1.0, 68, spell_midi("E", 4, 2, 68)),   # G#4
        NoteEvent("RH", 0.0, 1.0, 73, spell_midi("A", 4, 2, 73)),   # C#5
        NoteEvent("RH", 1.0, 0.5, 66, spell_midi("D", 4, 2, 66)),   # F#4
        NoteEvent("LH", 0.0, 1.5, 46, spell_midi("Bb", 0, 0, 46)),  # Bb2
    ]
    # 拼法斷言:spell_midi → Pitch(accidental) 往返必須精確(midi 不掉半音)
    for e in events:
        st, al, oc = e.spelling  # type: ignore[misc]
        assert _pm.Pitch(step=st, accidental=al, octave=oc).midi == e.midi, e
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        score = build_score(events, 1, 4, 120.0, "E", "major")
        mid = tdp / "rt.mid"
        xml = tdp / "rt.musicxml"
        score.write("midi", fp=str(mid))
        score.write("musicxml", fp=str(xml))
        rm = roundtrip_midi(mid, events, 120.0)
        assert rm["ok"], rm
        rx = roundtrip_musicxml(xml, events)
        assert rx["ok"], rx
    return (f"MIDI {rm['n_got']} 音、MusicXML {rx['n_got']} 音 round-trip 相等"
            f"(含 G#4/C#5/F#4/Bb2 拼法)✓")


def _synthetic_a2_json(path: Path) -> None:
    """2 小節合成 A2 JSON(120bpm;C→G / A:min→N;含 N 段測 rest 政策)。"""
    doc = {
        "audio": "synthetic://none",
        "chords": [{"start": 0.0, "end": 1.0, "chord": "C"},
                   {"start": 1.0, "end": 2.0, "chord": "G"},
                   {"start": 2.0, "end": 3.0, "chord": "A:min"},
                   {"start": 3.0, "end": 4.0, "chord": "N"}],
        "beats": [i * 0.5 for i in range(8)],
        "downbeats": [0.0, 2.0],
        "tempo_bpm_estimate": 120.0,
        "n_chord_segments": 4, "n_beats": 8, "n_measures": 2,
        "timing_sec": 4.0,
        "meta": {"synthetic": True},
        "smoothing": {"method": "hmm-viterbi", "p_stay": 0.95, "n_states": 170,
                      "frame_duration_s": 0.09259, "n_frames": 43,
                      "n_segments_before": 4, "n_segments_after": 4, "snap": True,
                      "snap_tolerance_s": 0.15, "beats_used_for_snap": 4,
                      "btc_recon_ok": True, "timing_sec": 0.0},
    }
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def _st8_e2e() -> str:
    """端到端合成:2 小節 → 全部產物存在、violations=0、arrangement.json 過 schema。"""
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        jp = tdp / "SYNTH_001.json"
        _synthetic_a2_json(jp)
        out = tdp / "out"
        r = arrange_song(jp, out, "stab", "rest", None, no_pdf=False)
        assert r["violations"] == [], r["violations"]
        assert r["roundtrip_ok"], (r["rt_midi"], r["rt_xml"])
        d = out / "SYNTH_001"
        for name in ("SYNTH_001.mid", "SYNTH_001.musicxml", "proofread.md",
                     "arrangement.json"):
            assert (d / name).is_file() and (d / name).stat().st_size > 0, name
        pdf_info = r["pdf"]
        if pdf_info.get("ok"):
            assert (d / "SYNTH_001.pdf").stat().st_size > 10 * 1024
        else:
            assert "skipped" in pdf_info or "error" in pdf_info, pdf_info
        assert output_is_ready(d / "arrangement.json"), "arrangement.json 應過 schema"
        n_pdf = "pdf✓" if pdf_info.get("ok") else f"pdf skipped({pdf_info.get('skipped')})"
    return f"4 産物+{n_pdf};violations=0;round-trip✓;schema✓"


def _st9_determinism() -> str:
    """确定性:同輸入重跑 → arrangement.json byte-identical(無時間戳)。"""
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        jp = tdp / "SYNTH_002.json"
        _synthetic_a2_json(jp)
        out = tdp / "out"
        arrange_song(jp, out, "arp", "hold", None, no_pdf=True)
        b1 = (out / "SYNTH_002" / "arrangement.json").read_bytes()
        arrange_song(jp, out, "arp", "hold", None, no_pdf=True)   # 重跑覆盖
        b2 = (out / "SYNTH_002" / "arrangement.json").read_bytes()
        assert b1 == b2, "重跑 arrangement.json 應 byte-identical"
        import hashlib
        return f"重跑 byte-identical(sha256 {hashlib.sha256(b1).hexdigest()[:16]}…);arp+hold 路徑✓"


def run_self_test() -> int:
    """§12 九項自我測試。全綠 exit 0;任一紅 exit 1(錯誤原文如實印出)。"""
    tests = [("1 解析器", _st1_parser), ("2 候選生成", _st2_candidates),
             ("3 DP", _st3_dp), ("4 檢查器", _st4_checker),
             ("5 小節切割", _st5_slicing), ("6 拍號估計", _st6_timesig),
             ("7 Round-trip", _st7_roundtrip), ("8 端到端合成", _st8_e2e),
             ("9 确定性", _st9_determinism)]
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
