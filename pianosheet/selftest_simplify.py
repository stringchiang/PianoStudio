"""Self-tests with teeth (mutation checks) for beginner simplification, transposition, and fingering."""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

from pianosheet.arrange import check_playability
from pianosheet.common import MeasureInfo, ScoreNote, SongBlueprint
from pianosheet.engrave import (
    build_piano_solo_score,
    export_musicxml_and_midi,
    verify_roundtrip,
)


def _test_1_playability_and_fingering_xml() -> str:
    # Parameterized RH/LH count and span guards
    rh3 = [
        ScoreNote(0, 4, 60, "RH", 80),
        ScoreNote(0, 4, 64, "RH", 80),
        ScoreNote(0, 4, 67, "RH", 80),
    ]
    assert check_playability(rh3, max_rh_notes=3, max_rh_span=7) == []
    kinds_rh_cnt = {v["kind"] for v in check_playability(rh3, max_rh_notes=2, max_rh_span=7)}
    assert "rh_count" in kinds_rh_cnt, kinds_rh_cnt

    rh_wide = [ScoreNote(0, 4, 60, "RH", 80), ScoreNote(0, 4, 68, "RH", 80)]
    kinds_rh_sp = {v["kind"] for v in check_playability(rh_wide, max_rh_span=7)}
    assert "rh_span" in kinds_rh_sp, kinds_rh_sp

    lh2 = [ScoreNote(0, 4, 48, "LH", 80), ScoreNote(0, 4, 55, "LH", 80)]
    assert check_playability(lh2, max_lh_notes=2, max_lh_span=7) == []
    kinds_lh_cnt = {v["kind"] for v in check_playability(lh2, max_lh_notes=1, max_lh_span=7)}
    assert "lh_count" in kinds_lh_cnt, kinds_lh_cnt

    lh_wide = [ScoreNote(0, 4, 48, "LH", 80), ScoreNote(0, 4, 56, "LH", 80)]
    kinds_lh_sp = {v["kind"] for v in check_playability(lh_wide, max_lh_notes=2, max_lh_span=7)}
    assert "lh_span" in kinds_lh_sp, kinds_lh_sp

    # MusicXML fingering engraving with explicit above (RH) / below (LH) placement
    measures = [MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, "")]
    bp = SongBlueprint(
        song_id="fing-xml",
        title="Fingering XML Test",
        audio_path=None,
        bpm=120.0,
        meter_num=4,
        meter_den=4,
        key_tonic="C",
        key_mode="major",
        measures=measures,
        vocal_notes=[],
        ins_notes=[],
        chords=[],
        sections=[],
    )
    notes = [
        ScoreNote(0, 8, 64, "RH", 80, fingering=3),
        ScoreNote(0, 8, 48, "LH", 80, fingering=5),
        ScoreNote(8, 16, 60, "RH", 80, fingering=1),
        ScoreNote(8, 16, 64, "RH", 80, fingering=3),
        ScoreNote(8, 16, 67, "RH", 80, fingering=5),
    ]
    score, logical = build_piano_solo_score(bp, notes)
    with tempfile.TemporaryDirectory() as td:
        xml = Path(td) / "f.musicxml"
        mid = Path(td) / "f.mid"
        export_musicxml_and_midi(score, xml, mid)
        txt = xml.read_text(encoding="utf-8")
        assert re.search(r'<fingering[^>]*placement="above"[^>]*>3</fingering>', txt), txt
        assert re.search(r'<fingering[^>]*placement="below"[^>]*>5</fingering>', txt), txt
        rt = verify_roundtrip(xml, mid, logical, bpm=120.0)
        assert rt["ok"], rt
    return "parameterized RH/LH limits + <fingering> above/below + round-trip PASS"


def _test_2_dp_fingering_scale_and_chords() -> str:
    from pianosheet.fingering import assign_fingerings

    # C-major ascending scale (8 notes)
    scale_midis = [60, 62, 64, 65, 67, 69, 71, 72]
    scale_rh = [ScoreNote(i * 2, i * 2 + 2, m, "RH", 80) for i, m in enumerate(scale_midis)]
    out_rh = assign_fingerings(scale_rh)
    f_rh = [n.fingering for n in out_rh]
    assert all(f in {1, 2, 3, 4, 5} for f in f_rh), f_rh
    # Ascending scale should span smoothly from thumb/low finger up to high finger
    assert f_rh[0] in {1, 2} and f_rh[-1] in {4, 5}, f_rh
    # No consecutive identical fingers on distinct pitches
    assert all(f_rh[i] != f_rh[i + 1] for i in range(len(f_rh) - 1)), f_rh

    # 3-note triads: RH C-E-G -> (1, 3, 5), LH C-E-G -> (5, 3, 1)
    triad_rh = [
        ScoreNote(0, 8, 60, "RH", 80),
        ScoreNote(0, 8, 64, "RH", 80),
        ScoreNote(0, 8, 67, "RH", 80),
    ]
    out_tr = sorted(assign_fingerings(triad_rh), key=lambda n: n.midi)
    assert [n.fingering for n in out_tr] == [1, 3, 5], [n.fingering for n in out_tr]

    triad_lh = [
        ScoreNote(0, 8, 48, "LH", 80),
        ScoreNote(0, 8, 52, "LH", 80),
        ScoreNote(0, 8, 55, "LH", 80),
    ]
    out_tl = sorted(assign_fingerings(triad_lh), key=lambda n: n.midi)
    assert [n.fingering for n in out_tl] == [5, 3, 1], [n.fingering for n in out_tl]

    # Vocal notes untouched
    voc = [ScoreNote(0, 4, 67, "Vocal", 80)]
    assert assign_fingerings(voc)[0].fingering is None
    return f"scale={f_rh}, RH triad=(1,3,5), LH triad=(5,3,1)"


def _test_3_fingering_2voice_no_collision() -> str:
    from pianosheet.fingering import assign_fingerings

    # Exact g-dragon-untitled m36 beat 4 texture in RH:
    # v1: F#4(66) + B4(71) held 12..16
    # v2: D#4(63) 12..13 -> E4(64) 13..14 -> D#4(63) 14..15 -> C#4(61) 15..18
    notes = [
        ScoreNote(12, 16, 66, "RH", 90, voice=1),
        ScoreNote(12, 16, 71, "RH", 100, voice=1),
        ScoreNote(12, 13, 63, "RH", 85, voice=2),
        ScoreNote(13, 14, 64, "RH", 80, voice=2),
        ScoreNote(14, 15, 63, "RH", 78, voice=2),
        ScoreNote(15, 18, 61, "RH", 82, voice=2),
    ]
    out = assign_fingerings(notes)
    assert all(n.fingering in {1, 2, 3, 4, 5} for n in out), out
    # Every simultaneously sounding pair in RH must have distinct fingerings
    for i in range(len(out)):
        for j in range(i + 1, len(out)):
            a, b = out[i], out[j]
            if a.slot_on < b.slot_off and b.slot_on < a.slot_off:
                assert a.fingering != b.fingering, f"Finger collision: {a} vs {b}"
                if a.midi < b.midi:
                    assert a.fingering < b.fingering, f"Crossed RH fingers: {a} vs {b}"
                elif b.midi < a.midi:
                    assert b.fingering < a.fingering, f"Crossed RH fingers: {a} vs {b}"
    return "2-voice RH m36 texture has zero finger collisions & proper order"


def run_self_test() -> int:
    tests = [
        ("1 Playability limits & fingering XML", _test_1_playability_and_fingering_xml),
        ("2 DP fingering scale & chords", _test_2_dp_fingering_scale_and_chords),
        ("3 DP fingering 2-voice no collision", _test_3_fingering_2voice_no_collision),
    ]
    passed = 0
    for name, fn in tests:
        try:
            detail = fn()
            passed += 1
            print(f"  [PASS] {name}: {detail}")
        except Exception as exc:
            print(f"  [FAIL] {name}: {type(exc).__name__}: {exc}")
    print(f"\nself-test: {passed}/{len(tests)} passed")
    return 0 if passed == len(tests) else 1


if __name__ == "__main__":
    import sys

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(run_self_test())
