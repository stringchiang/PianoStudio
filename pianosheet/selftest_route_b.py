"""Self-tests with teeth for Route B Track A transcription & engraving upgrades.

Usage:
    python -m pianosheet.selftest_route_b
"""
from __future__ import annotations

import sys
import tempfile
from fractions import Fraction
from pathlib import Path
from typing import Callable

from pianosheet.arrange import check_playability
from pianosheet.common import ScoreNote
from pianosheet.transkun_adapter import load_transkun_notes


def test_score_note_exact_fraction_fields() -> str:
    base = ScoreNote(1, 3, 60, "RH")
    assert base.arpeggiate is False
    assert base.arpeggiate_dir is None
    assert base.rolled_group_id is None
    assert base.tuplet_beat_slot is None
    assert base.tuplet_sub_on is None
    assert base.tuplet_sub_dur is None
    assert base.tuplet_ratio is None
    assert base.exact_start_ql == Fraction(1, 4)
    assert base.exact_end_ql == Fraction(3, 4)
    assert abs(base.quarter_length - 0.5) < 1e-9

    trip = ScoreNote(
        1, 3, 60, "RH",
        tuplet_beat_slot=0,
        tuplet_sub_on=1,
        tuplet_sub_dur=1,
        tuplet_ratio=(3, 2),
    )
    assert trip.exact_start_ql == Fraction(1, 3), trip.exact_start_ql
    assert trip.exact_end_ql == Fraction(2, 3), trip.exact_end_ql
    assert abs(trip.quarter_length - (1.0 / 3.0)) < 1e-9
    return "ScoreNote 7 optional fields + exact Fraction properties OK"


def test_check_playability_exact_fraction_overlap() -> str:
    # Review Focus #1: exact Fraction intervals must avoid false overlap at 2/3
    rh_trip = ScoreNote(
        1, 3, 60, "RH",
        tuplet_beat_slot=0,
        tuplet_sub_on=1,
        tuplet_sub_dur=1,
        tuplet_ratio=(3, 2),
    )
    lh_adj_trip = ScoreNote(
        3, 4, 60, "LH",
        tuplet_beat_slot=0,
        tuplet_sub_on=2,
        tuplet_sub_dur=1,
        tuplet_ratio=(3, 2),
    )
    v_adj = check_playability([rh_trip, lh_adj_trip])
    assert v_adj == [], f"Expected 0 violations for adjacent triplets, got {v_adj}"

    # Overlapping LH [1/2, 1) must be caught against RH [1/3, 2/3)
    lh_overlap = ScoreNote(2, 4, 60, "LH")
    v_ov = check_playability([rh_trip, lh_overlap])
    kinds = {v["kind"] for v in v_ov}
    assert "cross_hands" in kinds, f"Expected cross_hands violation, got {v_ov}"
    return "exact Fraction check_playability adjacent OK, overlap caught"


def test_transkun_pedal_intervals_in_stats() -> str:
    import pretty_midi

    pm = pretty_midi.PrettyMIDI(initial_tempo=120.0)
    inst = pretty_midi.Instrument(program=0, name="Piano")
    inst.notes.append(pretty_midi.Note(velocity=80, pitch=60, start=0.1, end=1.0))
    inst.control_changes.append(pretty_midi.ControlChange(number=64, value=127, time=0.2))
    inst.control_changes.append(pretty_midi.ControlChange(number=64, value=0, time=1.5))
    pm.instruments.append(inst)
    with tempfile.TemporaryDirectory() as td:
        mp = Path(td) / "pedal.mid"
        pm.write(str(mp))
        _notes, stats = load_transkun_notes(mp)
    assert "pedal_intervals" in stats, f"Missing pedal_intervals in stats: {stats.keys()}"
    iv = stats["pedal_intervals"]
    assert len(iv) == 1, iv
    assert abs(iv[0][0] - 0.2) < 0.02 and abs(iv[0][1] - 1.5) < 0.02, iv
    return f"pedal_intervals={iv}"


def _all_tests() -> list[tuple[str, Callable[[], str]]]:
    return [
        ("score_note_exact_fraction_fields", test_score_note_exact_fraction_fields),
        ("check_playability_exact_fraction_overlap", test_check_playability_exact_fraction_overlap),
        ("transkun_pedal_intervals_in_stats", test_transkun_pedal_intervals_in_stats),
    ]


def run_self_test() -> int:
    tests = _all_tests()
    failed = 0
    for name, fn in tests:
        try:
            detail = fn()
            print(f"[PASS] {name}: {detail}")
        except Exception as exc:
            failed += 1
            print(f"[FAIL] {name}: {type(exc).__name__}: {exc}")
    print(f"selftest_route_b: {len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(run_self_test())
