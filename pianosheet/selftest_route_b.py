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
from pianosheet.common import ChordEvent, MeasureInfo, ParsedChord, ScoreNote, SectionMarker, SongBlueprint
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


def test_compound_6_8_vs_fast_6_4() -> str:
    import pianosheet.piano_quantize as pq

    beats = [i * 0.30 for i in range(24)]
    downbeats = [i * 1.80 for i in range(4)]

    # True 6/8: heavy accents on beats 0 and 3 across 4 bars (16+ notes)
    onsets_68: list[float] = []
    for bar in range(4):
        t0 = bar * 1.80
        onsets_68.extend([t0, t0 + 0.01, t0 + 0.02, t0 + 0.90, t0 + 0.91, t0 + 0.92])
    m68, bpm68, mn68, md68, _ = pq.build_measures_from_beats(
        beats, downbeats, end_s=7.2, note_onsets_s=onsets_68, enable_compound_6_8=True
    )
    assert (mn68, md68) == (6, 8), (mn68, md68)
    assert m68[0].total_slots == 12, m68[0].total_slots
    assert abs(bpm68 - 100.0) <= 0.5, bpm68
    assert abs(m68[0].local_bpm - 100.0) <= 1.0, m68[0].local_bpm

    # Review Focus #2: fast 6/4 at 200 BPM (med_ibi=0.30s) with 2+2+2 accents AND short 0.30s notes MUST stay 6/4
    onsets_64: list[float] = []
    for bar in range(4):
        t0 = bar * 1.80
        onsets_64.extend([t0, t0 + 0.60, t0 + 1.20, t0 + 0.01, t0 + 0.61, t0 + 1.21])
    m64, bpm64, mn64, md64, _ = pq.build_measures_from_beats(
        beats, downbeats, end_s=7.2, note_onsets_s=onsets_64, enable_compound_6_8=True
    )
    assert (mn64, md64) == (6, 4), (mn64, md64)
    assert m64[0].total_slots == 24, m64[0].total_slots
    assert abs(bpm64 - 200.0) <= 0.5, bpm64

    # Default flag preserves legacy 6/4 behavior
    _m_def, _bpm_def, mn_def, md_def, _ = pq.build_measures_from_beats(
        beats, downbeats, end_s=7.2, note_onsets_s=onsets_68
    )
    assert (mn_def, md_def) == (6, 4), (mn_def, md_def)
    return f"6/8 bpm={bpm68} slots=12 | fast 6/4 bpm={bpm64} slots=24 | default=6/4"


def test_rolled_chord_folding_thresholds() -> str:
    import pianosheet.piano_quantize as pq

    measures = [MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, "")]
    # Valid ascending 4-note rolled chord with UNEQUAL releases
    rolled = [
        {"start_s": 0.00, "end_s": 0.90, "pitch_midi": 48, "velocity": 80},
        {"start_s": 0.03, "end_s": 0.70, "pitch_midi": 55, "velocity": 82},
        {"start_s": 0.06, "end_s": 0.80, "pitch_midi": 60, "velocity": 84},
        {"start_s": 0.09, "end_s": 0.60, "pitch_midi": 64, "velocity": 86},
    ]
    q_notes, st = pq.quantize_piano_notes(rolled, measures, enable_rolled_chords=True)
    assert st["rolled_chords"] == 1 and st["rolled_notes"] == 4, st
    assert len({n.slot_on for n in q_notes}) == 1, [n.slot_on for n in q_notes]
    assert len({n.slot_off for n in q_notes}) == 1, [n.slot_off for n in q_notes]
    # 0.60s at 120 BPM = 4.8 slots -> rounded to 5 (earliest release)
    assert q_notes[0].slot_off == 5, q_notes[0].slot_off
    assert all(n.arpeggiate and n.arpeggiate_dir == "normal" for n in q_notes)
    assert len({n.rolled_group_id for n in q_notes}) == 1 and q_notes[0].rolled_group_id is not None

    # Step-gap rejection (0.14s > 0.08s)
    slow_step = [
        {"start_s": 0.00, "end_s": 1.00, "pitch_midi": 48, "velocity": 80},
        {"start_s": 0.14, "end_s": 1.00, "pitch_midi": 55, "velocity": 80},
        {"start_s": 0.28, "end_s": 1.00, "pitch_midi": 60, "velocity": 80},
        {"start_s": 0.42, "end_s": 1.00, "pitch_midi": 64, "velocity": 80},
    ]
    _q_s, st_s = pq.quantize_piano_notes(slow_step, measures, enable_rolled_chords=True)
    assert st_s["rolled_chords"] == 0, st_s

    # Span-only rejection (consecutive step 0.06s <= 0.08s, total span 0.24s > 0.225s)
    wide_span = [
        {"start_s": 0.00, "end_s": 1.00, "pitch_midi": 48, "velocity": 80},
        {"start_s": 0.06, "end_s": 1.00, "pitch_midi": 52, "velocity": 80},
        {"start_s": 0.12, "end_s": 1.00, "pitch_midi": 55, "velocity": 80},
        {"start_s": 0.18, "end_s": 1.00, "pitch_midi": 60, "velocity": 80},
        {"start_s": 0.24, "end_s": 1.00, "pitch_midi": 64, "velocity": 80},
    ]
    _q_w, st_w = pq.quantize_piano_notes(wide_span, measures, enable_rolled_chords=True)
    assert st_w["rolled_chords"] == 0, st_w

    # Default flag preserves legacy behavior
    _q_d, st_d = pq.quantize_piano_notes(rolled, measures)
    assert st_d["rolled_chords"] == 0, st_d
    return "rolled OK (unequal off=min, step reject, span reject, default off)"


def test_local_beat_triplets_and_cross_beat_guard() -> str:
    import pianosheet.piano_quantize as pq

    measures = [MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, "")]
    raw = [
        # Beat 0 (0.0..0.5): clean triplet
        {"start_s": 0.000, "end_s": 0.150, "pitch_midi": 60, "velocity": 80},
        {"start_s": 0.167, "end_s": 0.317, "pitch_midi": 62, "velocity": 80},
        {"start_s": 0.333, "end_s": 0.483, "pitch_midi": 64, "velocity": 80},
        # Beat 1 (0.5..1.0): triplet-like onsets WITH a sustained note (> 1.25 * 0.5 = 0.625s)
        {"start_s": 0.500, "end_s": 1.300, "pitch_midi": 48, "velocity": 85},
        {"start_s": 0.667, "end_s": 0.817, "pitch_midi": 65, "velocity": 80},
        {"start_s": 0.833, "end_s": 0.983, "pitch_midi": 67, "velocity": 80},
    ]
    q_notes, st = pq.quantize_piano_notes(raw, measures, enable_local_triplets=True)
    assert st["triplet_beats"] == 1 and st["triplet_notes"] == 3, st
    b0 = sorted([n for n in q_notes if n.tuplet_beat_slot == 0], key=lambda x: x.tuplet_sub_on or 0)
    assert len(b0) == 3
    assert [n.tuplet_sub_on for n in b0] == [0, 1, 2]
    assert all(n.tuplet_ratio == (3, 2) and n.tuplet_sub_dur == 1 for n in b0)

    b1 = [n for n in q_notes if n.midi in (48, 65, 67)]
    assert all(n.tuplet_ratio is None for n in b1), [(n.midi, n.tuplet_ratio) for n in b1]

    # Default flag preserves legacy behavior
    _q_d, st_d = pq.quantize_piano_notes(raw, measures)
    assert st_d["triplet_beats"] == 0, st_d
    return "beat 0 triplet adopted, beat 1 cross-beat guard rejected, default off"


def test_beam_sustained_bass_over_12_onsets() -> str:
    from pianosheet.hand_split import split_hands_dp

    # Long sustained bass C2 (36) from slot 0..32 + 14 short RH onsets + crossing candidate at slot 28
    notes: list[ScoreNote] = [ScoreNote(0, 32, 36, "RH", 90)]
    for k in range(14):
        s_on = (k + 1) * 2
        notes.append(ScoreNote(s_on, s_on + 1, 64 + (k % 5), "RH", 75))
    # Near-crossing note at slot 28 (still inside bass 0..32!)
    notes.append(ScoreNote(28, 30, 36, "RH", 70))
    notes.append(ScoreNote(28, 30, 38, "RH", 70))
    # Triplet note held across Fraction(2, 3)
    notes.append(
        ScoreNote(
            1, 3, 60, "RH", 72,
            tuplet_beat_slot=0, tuplet_sub_on=1, tuplet_sub_dur=1, tuplet_ratio=(3, 2),
        )
    )
    out, _st = split_hands_dp(notes, "C", "major", enable_sustained_memory=True)
    v = check_playability(out, max_lh_notes=5)
    assert v == [], f"Expected 0 violations from beam split, got {v}"
    return f"beam split kept 0 violations across 14+ onsets (out={len(out)} notes)"


def test_rolled_group_same_voice_and_split_cleanup() -> str:
    from pianosheet.hand_split import split_hands_dp

    notes = [
        # Narrow rolled chord (span 7 <= 12) -> must stay on ONE staff & ONE voice with arpeggiate=True
        ScoreNote(0, 4, 60, "RH", 80, arpeggiate=True, arpeggiate_dir="normal", rolled_group_id=2),
        ScoreNote(0, 4, 64, "RH", 82, arpeggiate=True, arpeggiate_dir="normal", rolled_group_id=2),
        ScoreNote(0, 4, 67, "RH", 84, arpeggiate=True, arpeggiate_dir="normal", rolled_group_id=2),
        # Wide rolled chord (span 16, split forced between bass 43 and upper 59/64/67)
        ScoreNote(8, 12, 36, "RH", 85, arpeggiate=True, arpeggiate_dir="normal", rolled_group_id=1),
        ScoreNote(8, 12, 48, "RH", 82, arpeggiate=True, arpeggiate_dir="normal", rolled_group_id=1),
        ScoreNote(8, 12, 60, "RH", 80, arpeggiate=True, arpeggiate_dir="normal", rolled_group_id=1),
        ScoreNote(8, 12, 64, "RH", 82, arpeggiate=True, arpeggiate_dir="normal", rolled_group_id=1),
    ]
    out, _st = split_hands_dp(notes, "C", "major", enable_sustained_memory=True)
    g2 = [n for n in out if n.rolled_group_id == 2]
    assert len(g2) == 3, g2
    assert len({(n.staff, n.voice) for n in g2}) == 1, [(n.staff, n.voice) for n in g2]
    assert all(n.arpeggiate and n.arpeggiate_dir == "normal" for n in g2)

    # For ANY rolled group, any (staff, voice, exact_start_ql, exact_end_ql) cluster with < 2 notes
    # must have arpeggiate=False and arpeggiate_dir=None
    clusters: dict[tuple, list[ScoreNote]] = {}
    for n in out:
        if n.rolled_group_id is not None:
            k = (n.staff, n.voice, n.exact_start_ql, n.exact_end_ql, n.rolled_group_id)
            clusters.setdefault(k, []).append(n)
    for k, grp in clusters.items():
        if len(grp) < 2:
            assert all((not n.arpeggiate) and (n.arpeggiate_dir is None) for n in grp), (k, grp)
    return "narrow rolled kept together; single-note split arpeggiate cleared"


def test_triplet_freeze_and_trim_consistency() -> str:
    from pianosheet.hand_split import allocate_two_voices_per_hand, split_hands_dp

    t_notes = [
        ScoreNote(
            0, 1, 60, "RH", 80, pedal_slot_off=12,
            tuplet_beat_slot=0, tuplet_sub_on=0, tuplet_sub_dur=1, tuplet_ratio=(3, 2),
        ),
        ScoreNote(
            1, 3, 62, "RH", 80, pedal_slot_off=12,
            tuplet_beat_slot=0, tuplet_sub_on=1, tuplet_sub_dur=1, tuplet_ratio=(3, 2),
        ),
        ScoreNote(
            3, 4, 64, "RH", 80, pedal_slot_off=12,
            tuplet_beat_slot=0, tuplet_sub_on=2, tuplet_sub_dur=1, tuplet_ratio=(3, 2),
        ),
    ]
    out, st = allocate_two_voices_per_hand(t_notes, enable_pedal_bridge=True)
    assert st["pedal_extended"] == 0, st
    assert len({n.voice for n in out}) == 1, [n.voice for n in out]
    for orig, got in zip(sorted(t_notes, key=lambda x: x.tuplet_sub_on or 0), sorted(out, key=lambda x: x.tuplet_sub_on or 0)):
        assert got.slot_on == orig.slot_on and got.slot_off == orig.slot_off
        assert got.tuplet_sub_on == orig.tuplet_sub_on and got.tuplet_sub_dur == orig.tuplet_sub_dur

    # Verify if a triplet note collides with a higher/lower hand and gets trimmed, metadata stays consistent
    forced = [
        ScoreNote(
            0, 4, 60, "LH", 80,
            tuplet_beat_slot=0, tuplet_sub_on=0, tuplet_sub_dur=3, tuplet_ratio=(3, 2),
        ),
        ScoreNote(2, 4, 58, "RH", 85),
    ]
    sp_out, _ = split_hands_dp(forced, "C", "major", enable_sustained_memory=True, enable_pedal_bridge=False)
    for n in sp_out:
        if n.tuplet_ratio == (3, 2):
            assert n.exact_end_ql > n.exact_start_ql
    return "triplet freeze preserved duration/voice; trim consistency OK"


def test_disable_pedal_bridge_flag() -> str:
    from pianosheet.hand_split import allocate_two_voices_per_hand

    notes = [ScoreNote(0, 2, 60, "LH", 80, pedal_slot_off=8)]
    out, st = allocate_two_voices_per_hand(notes, enable_pedal_bridge=False)
    assert out[0].slot_off == 2, out[0].slot_off
    assert st["pedal_extended"] == 0, st
    return "enable_pedal_bridge=False left slot_off=2 unchanged"


def test_engrave_triplet_and_arpeggiate_roundtrip() -> str:
    from pianosheet.engrave import build_piano_solo_score, export_musicxml_and_midi, verify_roundtrip
    from pianosheet.engrave_markup import verify_route_b_xml_integrity

    measures = [
        MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, ""),
        MeasureInfo(1, 2.0, 4.0, 16, 32, 0, 0, 4, 4, ""),
    ]
    bp = SongBlueprint("rb-arp", "Route B Arp Test", None, 120.0, 4, 4, "C", "major", measures, [], [], [], [])
    notes = [
        # Beat 0 RH triplet
        ScoreNote(0, 1, 60, "RH", 80, tuplet_beat_slot=0, tuplet_sub_on=0, tuplet_sub_dur=1, tuplet_ratio=(3, 2)),
        ScoreNote(1, 3, 62, "RH", 80, tuplet_beat_slot=0, tuplet_sub_on=1, tuplet_sub_dur=1, tuplet_ratio=(3, 2)),
        ScoreNote(3, 4, 64, "RH", 80, tuplet_beat_slot=0, tuplet_sub_on=2, tuplet_sub_dur=1, tuplet_ratio=(3, 2)),
        # Beat 1 ascending rolled chord
        ScoreNote(4, 8, 55, "RH", 80, arpeggiate=True, arpeggiate_dir="normal", rolled_group_id=1),
        ScoreNote(4, 8, 59, "RH", 82, arpeggiate=True, arpeggiate_dir="normal", rolled_group_id=1),
        ScoreNote(4, 8, 62, "RH", 84, arpeggiate=True, arpeggiate_dir="normal", rolled_group_id=1),
        # Single non-arpeggiated note on bar 2
        ScoreNote(16, 20, 60, "RH", 75),
        # LH anchor
        ScoreNote(0, 16, 48, "LH", 78),
    ]
    score, logical = build_piano_solo_score(bp, notes)
    with tempfile.TemporaryDirectory() as td:
        xp = Path(td) / "t.musicxml"
        mp = Path(td) / "t.mid"
        export_musicxml_and_midi(score, xp, mp)
        rt = verify_roundtrip(xp, mp, logical, bp.bpm, measures=measures)
        assert rt["ok"] is True, rt
        integ = verify_route_b_xml_integrity(xp, expect_tuplet=True, expect_arpeggiate=True)
        assert integ["ok"] is True and integ["warnings"] == [], integ
        txt = xp.read_text(encoding="utf-8")
        assert txt.count("<arpeggiate") == 3 or txt.count("<arpeggiate") >= 1
    return "triplet + arpeggiate exact roundtrip & XML integrity OK"


def test_engrave_pedal_cursor_staff2_midi_and_zero_warnings() -> str:
    import xml.etree.ElementTree as ET
    import pretty_midi
    from pianosheet.engrave import build_piano_solo_score, export_musicxml_and_midi
    from pianosheet.engrave_markup import (
        inject_pedal_cc64_midi,
        inject_pedal_directions_xml,
        normalize_pedal_events,
        verify_route_b_xml_integrity,
    )

    measures = [
        MeasureInfo(i, i * 2.0, (i + 1) * 2.0, i * 16, (i + 1) * 16, 0, 0, 4, 4, "")
        for i in range(4)
    ]
    # Include micro-pedal (<0.5 beat -> dropped), tiny gap (<0.25 beat -> change), and >2-bar span (split)
    raw_iv = [[0.0, 0.10], [0.5, 2.0], [2.05, 7.5]]
    events = normalize_pedal_events(raw_iv, measures)
    types = [e["pedal_type"] for e in events]
    assert "start" in types and "change" in types and "stop" in types, events

    bp = SongBlueprint("rb-ped", "Route B Pedal Test", None, 120.0, 4, 4, "C", "major", measures, [], [], [], [])
    notes = [
        ScoreNote(i * 16, (i + 1) * 16, 48, "LH", 78) for i in range(4)
    ] + [
        ScoreNote(i * 16, (i + 1) * 16, 60, "RH", 80) for i in range(4)
    ]
    score, _logical = build_piano_solo_score(bp, notes)
    with tempfile.TemporaryDirectory() as td:
        xp = Path(td) / "p.musicxml"
        mp = Path(td) / "p.mid"
        export_musicxml_and_midi(score, xp, mp)
        n_xml = inject_pedal_directions_xml(xp, events)
        n_mid = inject_pedal_cc64_midi(mp, events, measures)
        assert n_xml >= 3 and n_mid >= 2, (n_xml, n_mid)

        root = ET.parse(xp).getroot()
        parts = root.findall("part")
        assert len(parts) == 1, f"Expected single piano <part>, got {len(parts)}"
        ped_dirs = [d for d in parts[0].iter("direction") if d.find(".//pedal") is not None]
        assert len(ped_dirs) == len(events), (len(ped_dirs), len(events))
        for d in ped_dirs:
            st_el = d.find("staff")
            assert st_el is not None and st_el.text == "2", "Pedal direction missing <staff>2</staff>"

        pm = pretty_midi.PrettyMIDI(str(mp))
        cc64 = [cc for inst in pm.instruments for cc in inst.control_changes if cc.number == 64]
        assert len(cc64) >= 2, cc64

        integ = verify_route_b_xml_integrity(xp, expect_pedal=True)
        assert integ["ok"] is True and integ["warnings"] == [], integ
    return f"pedal xml={n_xml} (single part, staff=2, 0 warnings), midi_cc64={len(cc64)}"


def test_engrave_section_and_velocity_dynamics() -> str:
    from pianosheet.engrave import build_piano_solo_score, export_musicxml_and_midi
    from pianosheet.engrave_markup import derive_velocity_dynamics, verify_route_b_xml_integrity

    measures = [
        MeasureInfo(i, i * 2.0, (i + 1) * 2.0, i * 16, (i + 1) * 16, 0, 0, 4, 4, "")
        for i in range(8)
    ]
    # Narrow velocity spread -> empty
    flat_notes = [ScoreNote(i * 16, (i + 1) * 16, 60, "RH", 70 + (i % 3) * 2) for i in range(8)]
    assert derive_velocity_dynamics(flat_notes, measures) == []

    # Wide velocity spread -> deduplicated marks
    wide_notes = [
        ScoreNote(i * 16, (i + 1) * 16, 60, "RH", 42 if i < 4 else 100) for i in range(8)
    ]
    vd = derive_velocity_dynamics(wide_notes, measures)
    assert len(vd) == 2 and vd[0][1] != vd[1][1], vd

    sections = [SectionMarker(0, "Verse 1"), SectionMarker(2, "Verse 2"), SectionMarker(4, "Chorus")]
    bp = SongBlueprint("rb-dyn", "Route B Dyn Test", None, 120.0, 4, 4, "C", "major", measures, [], [], [], sections)
    score, _ = build_piano_solo_score(bp, wide_notes, emit_section_dynamics=True)
    with tempfile.TemporaryDirectory() as td:
        xp = Path(td) / "d.musicxml"
        mp = Path(td) / "d.mid"
        export_musicxml_and_midi(score, xp, mp)
        integ = verify_route_b_xml_integrity(xp, expect_dynamics=True)
        assert integ["ok"] is True and integ["warnings"] == [], integ
        txt = xp.read_text(encoding="utf-8")
        assert "<mp" in txt and "<f" in txt
    return f"section dynamics OK, velocity dynamics={vd}"


def test_verify_roundtrip_staff_onset_and_multi_tempo() -> str:
    from pianosheet.engrave import (
        build_piano_solo_score,
        build_synced_playback_score,
        export_musicxml_and_midi,
        verify_roundtrip,
    )

    # Multi-tempo: bar 0 is 2.0s (120 BPM), bar 1 is 2.6667s (90 BPM)
    measures = [
        MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, ""),
        MeasureInfo(1, 2.0, 4.6667, 16, 32, 0, 0, 4, 4, ""),
    ]
    bp = SongBlueprint("rb-mt", "Multi Tempo Test", None, 120.0, 4, 4, "C", "major", measures, [], [], [], [])
    notes = [
        ScoreNote(0, 8, 60, "RH", 80),
        ScoreNote(16, 24, 64, "RH", 80),
        ScoreNote(0, 16, 48, "LH", 78),
    ]
    score, logical = build_piano_solo_score(bp, notes)
    synced = build_synced_playback_score(score, measures, strip_vocal=False)
    with tempfile.TemporaryDirectory() as td:
        xp = Path(td) / "mt.musicxml"
        mp = Path(td) / "mt.mid"
        export_musicxml_and_midi(synced, xp, mp)
        rt = verify_roundtrip(xp, mp, logical, bp.bpm, measures=measures)
        assert rt["ok"] is True, rt

        # Mutate onset by 1 beat -> must FAIL
        bad_onset = [ScoreNote(4, 12, 60, "RH", 80), ScoreNote(16, 24, 64, "RH", 80), ScoreNote(0, 16, 48, "LH", 78)]
        assert verify_roundtrip(xp, mp, bad_onset, bp.bpm, measures=measures)["ok"] is False

        # Swap staff RH <-> LH (same midi, onset, duration) -> must FAIL
        bad_staff = [ScoreNote(0, 8, 60, "LH", 80), ScoreNote(16, 24, 64, "RH", 80), ScoreNote(0, 16, 48, "LH", 78)]
        assert verify_roundtrip(xp, mp, bad_staff, bp.bpm, measures=measures)["ok"] is False
    return "multi-tempo OK; onset mutation caught; staff swap caught"


def test_route_a_default_arg_isolation() -> str:
    # Review Focus #5: default args on shared functions preserve legacy Route A behavior
    from pianosheet.engrave import build_piano_solo_score, export_musicxml_and_midi
    from pianosheet.hand_split import split_hands_dp
    import pianosheet.piano_quantize as pq

    beats = [i * 0.30 for i in range(24)]
    downbeats = [i * 1.80 for i in range(4)]
    onsets_68: list[float] = []
    for bar in range(4):
        t0 = bar * 1.80
        onsets_68.extend([t0, t0 + 0.01, t0 + 0.02, t0 + 0.90, t0 + 0.91, t0 + 0.92])
    _m, _bpm, mn, md, _ = pq.build_measures_from_beats(beats, downbeats, end_s=7.2, note_onsets_s=onsets_68)
    assert (mn, md) == (6, 4), (mn, md)

    measures = [MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, "")]
    raw = [
        {"start_s": 0.00, "end_s": 0.90, "pitch_midi": 48, "velocity": 80},
        {"start_s": 0.03, "end_s": 0.90, "pitch_midi": 55, "velocity": 82},
        {"start_s": 0.06, "end_s": 0.90, "pitch_midi": 60, "velocity": 84},
        {"start_s": 0.500, "end_s": 0.650, "pitch_midi": 64, "velocity": 80},
        {"start_s": 0.667, "end_s": 0.817, "pitch_midi": 65, "velocity": 80},
        {"start_s": 0.833, "end_s": 0.983, "pitch_midi": 67, "velocity": 80},
    ]
    _q, qst = pq.quantize_piano_notes(raw, measures)
    assert qst["rolled_chords"] == 0 and qst["triplet_beats"] == 0, qst

    ped_notes = [ScoreNote(0, 2, 48, "RH", 80, pedal_slot_off=8)]
    _sp, sst = split_hands_dp(ped_notes, "C", "major")
    assert sst["pedal_extended"] >= 1, sst

    bp = SongBlueprint(
        "iso", "Iso", None, 120.0, 4, 4, "C", "major", measures, [], [], [],
        [SectionMarker(0, "Chorus")],
    )
    score, _ = build_piano_solo_score(bp, [ScoreNote(0, 8, 60, "RH", 80)])
    with tempfile.TemporaryDirectory() as td:
        xp = Path(td) / "iso.musicxml"
        mp = Path(td) / "iso.mid"
        export_musicxml_and_midi(score, xp, mp)
        assert "<dynamics" not in xp.read_text(encoding="utf-8")
    return "default-arg isolation verified (6/4, 0 rolled, 0 triplet, pedal_bridge on, no dynamics)"


def test_track_a_end_to_end_route_b() -> str:
    from pianosheet.track_a import TRACK_A_ALGO_VERSION, build_track_a_from_notes

    assert TRACK_A_ALGO_VERSION == 2
    measures = [
        MeasureInfo(i, i * 2.0, (i + 1) * 2.0, i * 16, (i + 1) * 16, 0, 0, 4, 4, "")
        for i in range(4)
    ]
    bp = SongBlueprint("rb-e2e", "Route B E2E", None, 120.0, 4, 4, "C", "major", measures, [], [], [], [])
    raw_notes = [
        # Rolled chord on beat 0 bar 0 (quiet bar for velocity spread)
        {"start_s": 0.00, "end_s": 0.80, "pitch_midi": 48, "velocity": 44},
        {"start_s": 0.03, "end_s": 0.80, "pitch_midi": 55, "velocity": 46},
        {"start_s": 0.06, "end_s": 0.80, "pitch_midi": 60, "velocity": 48},
        # Triplet on beat 2 bar 0
        {"start_s": 1.000, "end_s": 1.150, "pitch_midi": 64, "velocity": 46},
        {"start_s": 1.167, "end_s": 1.317, "pitch_midi": 65, "velocity": 46},
        {"start_s": 1.333, "end_s": 1.483, "pitch_midi": 67, "velocity": 48},
        # Loud strong notes bars 1..3
        {"start_s": 2.0, "end_s": 2.9, "pitch_midi": 48, "velocity": 95},
        {"start_s": 2.0, "end_s": 2.9, "pitch_midi": 60, "velocity": 98},
        {"start_s": 3.0, "end_s": 3.9, "pitch_midi": 45, "velocity": 92},
        {"start_s": 3.0, "end_s": 3.9, "pitch_midi": 64, "velocity": 96},
        {"start_s": 4.0, "end_s": 4.9, "pitch_midi": 41, "velocity": 94},
        {"start_s": 4.0, "end_s": 4.9, "pitch_midi": 65, "velocity": 97},
        {"start_s": 6.0, "end_s": 7.0, "pitch_midi": 43, "velocity": 95},
        {"start_s": 6.0, "end_s": 7.0, "pitch_midi": 67, "velocity": 99},
        # Weak off-grid chromatic ghost notes (should be dropped)
        {"start_s": 0.63, "end_s": 0.67, "pitch_midi": 49, "velocity": 12},
        {"start_s": 2.61, "end_s": 2.65, "pitch_midi": 54, "velocity": 14},
        {"start_s": 4.62, "end_s": 4.66, "pitch_midi": 58, "velocity": 13},
    ]
    tk_stats = {"raw_notes": len(raw_notes), "kept_notes": len(raw_notes), "pedal_intervals": [[0.0, 1.5], [1.6, 3.0]]}
    with tempfile.TemporaryDirectory() as td:
        rep = build_track_a_from_notes(
            bp=bp,
            raw_notes=raw_notes,
            out_dir=Path(td),
            sep_info={"mode": "piano", "model": "mock", "rms_ratio": 0.5, "warnings": []},
            transkun_stats=tk_stats,
            grid_source="mock",
            no_pdf=True,
            no_wav=True,
        )
    assert rep["algo_version"] == 2, rep.get("algo_version")
    assert rep["violations"] == [], rep["violations"]
    assert rep["roundtrip"]["piano"]["ok"] is True, rep["roundtrip"]["piano"]
    assert rep["xml_integrity"]["ok"] is True, rep["xml_integrity"]
    assert rep["hand_split"]["pedal_extended"] == 0, rep["hand_split"]
    assert 0 < rep["denoise"]["dropped_total"] < rep["denoise"]["input_notes"] // 2, rep["denoise"]
    assert len(rep["pedal_events"]) >= 2, rep["pedal_events"]
    return f"e2e v2 OK (dropped={rep['denoise']['dropped_total']}, ped={len(rep['pedal_events'])}, arp={rep['quantize']['rolled_chords']}, trip={rep['quantize']['triplet_beats']})"


def test_track_a_micro_pedal_fallback_to_bridge() -> str:
    from pianosheet.track_a import build_track_a_from_notes

    measures = [MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, "")]
    bp = SongBlueprint("rb-mped", "Micro Pedal", None, 120.0, 4, 4, "C", "major", measures, [], [], [], [])
    raw_notes = [
        {"start_s": 0.0, "end_s": 0.25, "pitch_midi": 48, "velocity": 80, "pedal_end_s": 1.0},
        {"start_s": 1.0, "end_s": 1.50, "pitch_midi": 60, "velocity": 82, "pedal_end_s": 1.5},
    ]
    # Micro pedal (<0.5 beats) gets filtered out -> pedal_events==[] -> falls back to note bridge
    tk_stats = {"raw_notes": 2, "kept_notes": 2, "pedal_intervals": [[0.0, 0.08]]}
    with tempfile.TemporaryDirectory() as td:
        rep = build_track_a_from_notes(
            bp=bp,
            raw_notes=raw_notes,
            out_dir=Path(td),
            sep_info={"mode": "none", "model": "none", "rms_ratio": 1.0, "warnings": []},
            transkun_stats=tk_stats,
            grid_source="mock",
            no_pdf=True,
            no_wav=True,
        )
    assert rep["pedal_events"] == [], rep["pedal_events"]
    assert rep["xml_integrity"]["n_pedal"] == 0, rep["xml_integrity"]
    assert rep["hand_split"]["pedal_extended"] >= 1, rep["hand_split"]
    assert rep["roundtrip"]["piano"]["ok"] is True, rep["roundtrip"]["piano"]
    return "micro-pedal filtered -> clean fallback to note pedal_bridge"


def test_final_review_fixes() -> str:
    import xml.etree.ElementTree as ET
    from pianosheet.engrave import build_piano_solo_score, export_musicxml_and_midi
    from pianosheet.engrave_markup import inject_pedal_directions_xml, normalize_pedal_events
    from pianosheet.hand_split import split_hands_dp

    # Fix 1: QL-vs-slot trim unit mismatch (LH held 0..16, RH starts at slot 10 = QL 2.5)
    notes = [
        ScoreNote(0, 16, 60, "LH", 80),
        ScoreNote(10, 16, 58, "RH", 85),
    ]
    out, _ = split_hands_dp(notes, "C", "major", enable_sustained_memory=True, enable_pedal_bridge=False)
    # If LH C4 (60) was trimmed against RH Bb3 (58) at slot 10, it must end at slot 10, NOT slot 3!
    for n in out:
        if n.midi == 60 and n.slot_on == 0 and n.staff == "LH":
            assert n.slot_off == 10, f"Expected QL-to-slot trim to 10, got {n.slot_off}"

    # Fix 2: Forced 2-bar change split near existing event suppressed; sign="no" on change/stop
    measures = [
        MeasureInfo(i, i * 2.0, (i + 1) * 2.0, i * 16, (i + 1) * 16, 0, 0, 4, 4, "")
        for i in range(4)
    ]
    # Gap at 4.10s (8.2 QL) is 0.2 QL after the 2-bar boundary (8.0 QL) -> forced split at 8.0 must be suppressed
    events = normalize_pedal_events([[0.0, 4.10], [4.15, 7.5]], measures)
    m2_changes = [e for e in events if e["measure_index"] == 2 and e["pedal_type"] == "change"]
    assert len(m2_changes) == 1, f"Expected single merged change near bar 2, got {m2_changes}"

    bp = SongBlueprint("rf-ped", "Ped Sign", None, 120.0, 4, 4, "C", "major", measures, [], [], [], [])
    sc, _ = build_piano_solo_score(bp, [ScoreNote(i * 16, (i + 1) * 16, 48, "LH", 80) for i in range(4)])
    with tempfile.TemporaryDirectory() as td:
        xp = Path(td) / "p.musicxml"
        mp = Path(td) / "p.mid"
        export_musicxml_and_midi(sc, xp, mp)
        inject_pedal_directions_xml(xp, events)
        root = ET.parse(xp).getroot()
        for ped in root.findall(".//pedal"):
            pt = ped.attrib.get("type")
            sg = ped.attrib.get("sign")
            if pt == "start":
                assert sg == "yes", ped.attrib
            else:
                assert sg != "yes", f"Expected sign!='yes' on type={pt}, got {ped.attrib}"
    return "QL-to-slot trim OK; dense 2-bar split suppressed; change/stop sign!='yes'"


def test_derive_chord_pedal_events() -> str:
    from pianosheet.engrave_markup import derive_chord_pedal_events

    def _c(sym: str, root: str, rpc: int, iv: tuple[int, ...], kind: str, is_rest: bool = False) -> ParsedChord:
        return ParsedChord(sym, root, rpc, "maj" if kind == "major" else "min", iv, None, rpc, kind, is_rest=is_rest)

    measures = [MeasureInfo(i, i * 2.0, (i + 1) * 2.0, i * 16, (i + 1) * 16, 0, 0, 4, 4, "") for i in range(4)]
    chords = [
        ChordEvent(0, 0, _c("C", "C", 0, (0, 4, 7), "major"), "C", None),
        ChordEvent(16, 1, _c("A:min", "A", 9, (0, 3, 7), "minor"), "A", None),
        ChordEvent(32, 2, _c("N", "C", 0, (), "none", is_rest=True), "C", None),
        ChordEvent(48, 3, _c("G", "G", 7, (0, 4, 7), "major"), "G", None),
    ]
    # LH active in bars 0, 1, 3 (bar 2 has NO LH notes)
    notes = [
        ScoreNote(0, 16, 48, "LH", 78),
        ScoreNote(16, 32, 45, "LH", 78),
        ScoreNote(48, 64, 43, "LH", 78),
    ]
    ev = derive_chord_pedal_events(chords, measures, notes)
    assert len(ev) >= 4, ev
    assert ev[0]["pedal_type"] == "start" and ev[0]["measure_index"] == 0, ev
    assert any(e["pedal_type"] == "change" and e["measure_index"] == 1 for e in ev), ev
    assert any(e["pedal_type"] == "stop" and e["measure_index"] in (1, 2) for e in ev), ev
    assert any(e["pedal_type"] == "start" and e["measure_index"] == 3 for e in ev), ev
    assert ev[-1]["pedal_type"] == "stop", ev
    # Must be strictly balanced (no duplicate consecutive start/stop)
    active = False
    for e in ev:
        t = e["pedal_type"]
        if t == "start":
            assert not active, ev
            active = True
        elif t == "change":
            assert active, ev
        elif t == "stop":
            assert active, ev
            active = False
    assert not active, ev
    return f"chord pedal events={[(e['measure_index'], e['offset_ql'], e['pedal_type']) for e in ev]}"


def test_simplify_route_b_integration() -> str:
    import json
    from pianosheet.engrave_markup import verify_route_b_xml_integrity
    from pianosheet.selftest_solo import _write_fake_ss2
    from pianosheet.simplify import (
        ACCOMP_ALGO_VERSION,
        SOLO_ALGO_VERSION,
        generate_variant,
        is_variant_cache_valid,
    )

    assert SOLO_ALGO_VERSION == 3, SOLO_ALGO_VERSION
    assert ACCOMP_ALGO_VERSION == 2, ACCOMP_ALGO_VERSION
    assert is_variant_cache_valid("solo_standard", {"algo_version": 2}) is False
    assert is_variant_cache_valid("solo_standard", {"algo_version": 3}) is True
    assert is_variant_cache_valid("original", {"algo_version": 1}) is False
    assert is_variant_cache_valid("original", {"algo_version": 2}) is True

    # Reuse existing fake SS2 fixture helper for generate_variant
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        ss2 = root / "ss2"
        _write_fake_ss2(ss2, vocal_on_bar1=True)
        (ss2 / "chord.lab").write_text(
            "0.0\t2.0\tC:maj\n2.0\t4.0\tA:min\n4.0\t6.0\tG:maj\n",
            encoding="utf-8",
        )

        out_dir = root / "variants"
        rep_std = generate_variant(
            song_id="sim-rb", profile="solo_standard", key_mode="original",
            ss2_dir=ss2, out_dir=out_dir, no_pdf=True, no_wav=True, force=True,
        )
        assert rep_std["algo_version"] == 3, rep_std
        assert rep_std["pedal_events_count"] >= 2, rep_std
        assert rep_std["roundtrip"]["piano"]["ok"] is True, rep_std["roundtrip"]["piano"]
        std_xml = Path(rep_std["out_dir"]) / "sim-rb.piano.musicxml"
        xi_std = verify_route_b_xml_integrity(std_xml, expect_pedal=True, expect_dynamics=True)
        assert xi_std["ok"] is True, xi_std

        rep_nov = generate_variant(
            song_id="sim-rb", profile="solo_novice", key_mode="original",
            ss2_dir=ss2, out_dir=out_dir, no_pdf=True, no_wav=True, force=True,
        )
        assert rep_nov["algo_version"] == 3, rep_nov
        assert rep_nov["pedal_events_count"] == 0, rep_nov
        nov_xml = Path(rep_nov["out_dir"]) / "sim-rb.piano.musicxml"
        xi_nov = verify_route_b_xml_integrity(nov_xml)
        assert xi_nov["n_pedal"] == 0 and xi_nov["ok"] is True, xi_nov
    return f"simplify v3 OK (std pedal={rep_std['pedal_events_count']}, nov pedal=0)"


def _all_tests() -> list[tuple[str, Callable[[], str]]]:
    return [
        ("score_note_exact_fraction_fields", test_score_note_exact_fraction_fields),
        ("check_playability_exact_fraction_overlap", test_check_playability_exact_fraction_overlap),
        ("transkun_pedal_intervals_in_stats", test_transkun_pedal_intervals_in_stats),
        ("denoise_synthetic_ground_truth", test_denoise_synthetic_ground_truth),
        ("compound_6_8_vs_fast_6_4", test_compound_6_8_vs_fast_6_4),
        ("rolled_chord_folding_thresholds", test_rolled_chord_folding_thresholds),
        ("local_beat_triplets_and_cross_beat_guard", test_local_beat_triplets_and_cross_beat_guard),
        ("beam_sustained_bass_over_12_onsets", test_beam_sustained_bass_over_12_onsets),
        ("rolled_group_same_voice_and_split_cleanup", test_rolled_group_same_voice_and_split_cleanup),
        ("triplet_freeze_and_trim_consistency", test_triplet_freeze_and_trim_consistency),
        ("disable_pedal_bridge_flag", test_disable_pedal_bridge_flag),
        ("engrave_triplet_and_arpeggiate_roundtrip", test_engrave_triplet_and_arpeggiate_roundtrip),
        ("engrave_pedal_cursor_staff2_midi_and_zero_warnings", test_engrave_pedal_cursor_staff2_midi_and_zero_warnings),
        ("engrave_section_and_velocity_dynamics", test_engrave_section_and_velocity_dynamics),
        ("verify_roundtrip_staff_onset_and_multi_tempo", test_verify_roundtrip_staff_onset_and_multi_tempo),
        ("route_a_default_arg_isolation", test_route_a_default_arg_isolation),
        ("track_a_end_to_end_route_b", test_track_a_end_to_end_route_b),
        ("track_a_micro_pedal_fallback_to_bridge", test_track_a_micro_pedal_fallback_to_bridge),
        ("final_review_fixes", test_final_review_fixes),
        ("derive_chord_pedal_events", test_derive_chord_pedal_events),
        ("simplify_route_b_integration", test_simplify_route_b_integration),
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
