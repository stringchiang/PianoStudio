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


def run_self_test() -> int:
    tests = [
        ("1 Playability limits & fingering XML", _test_1_playability_and_fingering_xml),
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
