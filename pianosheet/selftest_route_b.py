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
from pianosheet.common import ChordEvent, MeasureInfo, ParsedChord, ScoreNote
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


def test_denoise_synthetic_ground_truth() -> str:
    from pianosheet.piano_denoise import denoise_piano_notes

    def _pc_chord(sym: str, root_name: str, root_pc: int, iv: tuple[int, ...], kind: str) -> ParsedChord:
        return ParsedChord(
            symbol=sym, root_name=root_name, root_pc=root_pc, quality="maj" if kind == "major" else "min",
            intervals=iv, bass_name=None, bass_pc=root_pc, music21_kind=kind, is_rest=False,
        )

    measures = [
        MeasureInfo(i, i * 2.0, (i + 1) * 2.0, i * 16, (i + 1) * 16, 0, 0, 4, 4, "")
        for i in range(4)
    ]
    chords = [
        ChordEvent(0, 0, _pc_chord("C", "C", 0, (0, 4, 7), "major"), "C", None),
        ChordEvent(16, 1, _pc_chord("A:min", "A", 9, (0, 3, 7), "minor"), "A", None),
        ChordEvent(32, 2, _pc_chord("F", "F", 5, (0, 4, 7), "major"), "F", None),
        ChordEvent(48, 3, _pc_chord("G", "G", 7, (0, 4, 7), "major"), "G", None),
    ]

    notes: list[dict] = []
    labels: dict[int, str] = {}

    def _add(t: float, dur: float, midi: int, vel: int, lbl: str) -> None:
        idx = len(notes)
        notes.append({"start_s": round(t, 4), "end_s": round(t + dur, 4), "pitch_midi": midi, "velocity": vel})
        labels[idx] = lbl

    # Bar 0..3: 32 strong chord/scale true notes
    bar_pitches = [(48, 55, 60, 64), (45, 52, 57, 60), (41, 48, 53, 57), (43, 50, 55, 59)]
    for b, ps in enumerate(bar_pitches):
        t0 = b * 2.0
        for j in range(4):
            _add(t0 + j * 0.5, 0.40, ps[j], 76 + (j % 3) * 6, "true")
            _add(t0 + j * 0.5, 0.40, ps[(j + 1) % 4] + 12 if j < 2 else ps[j], 66 + (j % 2) * 8, "true")

    # 4 soft top-voice melody notes (highest pitch within +/-0.08s, midi>=55, vel>=28)
    for b, mp in enumerate([72, 74, 76, 74]):
        _add(b * 2.0 + 0.25, 0.20, mp, 32, "melody")

    # 4 stepwise passing tones (+/-1 or +/-2 semitones between kept neighbors within 0.35s)
    for b, (lo, pt, hi) in enumerate([(60, 61, 62), (64, 65, 67), (62, 63, 64), (67, 66, 65)]):
        t0 = b * 2.0 + 1.0
        _add(t0 - 0.15, 0.20, lo, 78, "true")
        _add(t0, 0.08, pt, 29, "passing")
        _add(t0 + 0.15, 0.20, hi, 78, "true")

    # 16 synthetic crosstalk ghost notes (weak, short, off-grid, chromatic, below melody)
    ghost_specs = [
        (0.11, 0.04, 49, 14), (0.63, 0.05, 54, 16), (1.17, 0.04, 58, 12), (1.69, 0.06, 51, 18),
        (2.13, 0.03, 46, 15), (2.67, 0.05, 50, 17), (3.19, 0.04, 56, 11), (3.71, 0.06, 47, 19),
        (4.09, 0.04, 44, 13), (4.61, 0.05, 51, 16), (5.21, 0.04, 54, 14), (5.73, 0.05, 42, 18),
        (6.14, 0.03, 49, 12), (6.68, 0.05, 53, 15), (7.18, 0.04, 56, 17), (7.72, 0.06, 44, 14),
    ]
    for t, dur, midi, vel in ghost_specs:
        _add(t, dur, midi, vel, "ghost")

    # Pop separated mode
    kept_pop, st_pop = denoise_piano_notes(notes, measures, "C", "major", chords=chords, sep_mode="piano")
    assert st_pop["input_notes"] == len(notes)
    assert st_pop["input_notes"] == st_pop["kept_notes"] + st_pop["dropped_total"]
    for k in ("dropped_low_conf", "dropped_chromatic_weak", "exempted_melody", "exempted_passing", "sep_mode"):
        assert k in st_pop, f"Missing {k} in denoise stats"

    kept_keys = {(n["start_s"], n["pitch_midi"], n["velocity"]) for n in kept_pop}
    def _is_kept(idx: int) -> bool:
        n = notes[idx]
        return (n["start_s"], n["pitch_midi"], n["velocity"]) in kept_keys

    tp = sum(1 for i, lbl in labels.items() if lbl == "ghost" and not _is_kept(i))
    fp = sum(1 for i, lbl in labels.items() if lbl != "ghost" and not _is_kept(i))
    fn = sum(1 for i, lbl in labels.items() if lbl == "ghost" and _is_kept(i))
    n_true_all = sum(1 for lbl in labels.values() if lbl != "ghost")
    n_mel = sum(1 for lbl in labels.values() if lbl == "melody")
    n_pass = sum(1 for lbl in labels.values() if lbl == "passing")
    mel_ret = sum(1 for i, lbl in labels.items() if lbl == "melody" and _is_kept(i)) / n_mel
    pass_ret = sum(1 for i, lbl in labels.items() if lbl == "passing" and _is_kept(i)) / n_pass
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, tp + fn)
    fdr = fp / max(1, n_true_all)
    assert prec >= 0.85, f"ghost precision {prec:.3f} < 0.85 (tp={tp}, fp={fp}, fn={fn})"
    assert rec >= 0.80, f"ghost recall {rec:.3f} < 0.80 (tp={tp}, fp={fp}, fn={fn})"
    assert fdr <= 0.02, f"true false-drop {fdr:.3f} > 0.02 (fp={fp}, n_true={n_true_all})"
    assert mel_ret == 1.0, f"soft melody retention {mel_ret:.3f} != 1.0"
    assert pass_ret == 1.0, f"passing tone retention {pass_ret:.3f} != 1.0"

    # Pure piano conservative mode (+ weak in-key ornament)
    orn_note = {"start_s": 0.75, "end_s": 0.85, "pitch_midi": 64, "velocity": 24}
    kept_pure, _st_pure = denoise_piano_notes(
        notes + [orn_note], measures, "C", "major", chords=chords, sep_mode="none"
    )
    pure_keys = {(n["start_s"], n["pitch_midi"], n["velocity"]) for n in kept_pure}
    assert (orn_note["start_s"], orn_note["pitch_midi"], orn_note["velocity"]) in pure_keys, "Weak in-key ornament dropped in pure piano mode"
    fp_pure = sum(1 for i, lbl in labels.items() if lbl != "ghost" and (notes[i]["start_s"], notes[i]["pitch_midi"], notes[i]["velocity"]) not in pure_keys)
    fdr_pure = fp_pure / max(1, n_true_all)
    assert fdr_pure <= 0.005, f"pure piano false-drop {fdr_pure:.3f} > 0.005"
    return f"pop P={prec:.2f} R={rec:.2f} FDR={fdr:.3f} mel=100% pass=100% | pure FDR={fdr_pure:.3f}"


def _all_tests() -> list[tuple[str, Callable[[], str]]]:
    return [
        ("score_note_exact_fraction_fields", test_score_note_exact_fraction_fields),
        ("check_playability_exact_fraction_overlap", test_check_playability_exact_fraction_overlap),
        ("transkun_pedal_intervals_in_stats", test_transkun_pedal_intervals_in_stats),
        ("denoise_synthetic_ground_truth", test_denoise_synthetic_ground_truth),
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
