"""Self-tests with teeth (mutation checks) for PianoSheet v2 Track A."""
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
from pianosheet.hand_split import split_hands_dp
import pianosheet.piano_quantize as pq
from pianosheet.track_a import build_track_a_from_notes


def _test_1_ks_key_estimator() -> str:
    # A major triad weighted heavily
    a_maj = [
        {"start_s": 0.0, "end_s": 2.0, "pitch_midi": 57, "velocity": 90},
        {"start_s": 0.0, "end_s": 1.0, "pitch_midi": 61, "velocity": 80},
        {"start_s": 0.0, "end_s": 1.5, "pitch_midi": 64, "velocity": 85},
        {"start_s": 2.0, "end_s": 3.0, "pitch_midi": 57, "velocity": 95},
        {"start_s": 2.0, "end_s": 3.0, "pitch_midi": 69, "velocity": 95},
    ]
    tonic, mode, margin = pq.estimate_key_from_notes(a_maj)
    assert (tonic, mode) == ("A", "major") and margin > 0, (tonic, mode, margin)

    # D minor triad weighted heavily
    d_min = [
        {"start_s": 0.0, "end_s": 2.0, "pitch_midi": 50, "velocity": 95},
        {"start_s": 0.0, "end_s": 1.5, "pitch_midi": 53, "velocity": 85},
        {"start_s": 0.0, "end_s": 1.5, "pitch_midi": 57, "velocity": 85},
        {"start_s": 2.0, "end_s": 3.0, "pitch_midi": 62, "velocity": 95},
    ]
    t2, m2, _ = pq.estimate_key_from_notes(d_min)
    assert (t2, m2) == ("D", "minor"), (t2, m2)

    # Mutation: swapping major/minor profiles must change A major result
    old_maj, old_min = pq.KS_MAJOR, pq.KS_MINOR
    try:
        pq.KS_MAJOR, pq.KS_MINOR = old_min, old_maj
        mt, mm, _ = pq.estimate_key_from_notes(a_maj)
        assert (mt, mm) != ("A", "major"), "Mutation did not change K-S estimate"
    finally:
        pq.KS_MAJOR, pq.KS_MINOR = old_maj, old_min
    return "A major + D minor recovered + profile swap mutation caught"


def _test_2_half_speed_beat_grid_guard() -> str:
    # Simulate Beethoven mvt1: beats every 0.72s (~83 BPM), broken downbeats on every beat (median=1)
    beats = [0.5 + i * 0.72 for i in range(16)]
    broken_downbeats = list(beats)
    measures, bpm, m_num, m_den, mode = pq.build_measures_from_beats(beats, broken_downbeats, end_s=13.0)
    assert (m_num, m_den) == (4, 4) and mode == "beat_this_uniform_4_4", (m_num, m_den, mode)
    assert len(measures) >= 4 and all(m.end_s > m.start_s for m in measures)
    assert 80.0 <= bpm <= 86.0, bpm
    return f"broken median=1 guarded -> {m_num}/{m_den} ({len(measures)} bars, bpm={bpm})"


def _test_3_dp_hand_split() -> str:
    # Arpeggio crossing near Middle C + sustained bass A2 -> arpeggio stays in RH, bass in LH
    arp_notes = [
        ScoreNote(0, 8, 45, "RH", 85),  # A2 bass
        ScoreNote(0, 2, 57, "RH", 75),  # A3
        ScoreNote(2, 4, 61, "RH", 75),  # C#4
        ScoreNote(4, 6, 64, "RH", 75),  # E4
        ScoreNote(6, 8, 61, "RH", 75),  # C#4
        # Wide 2-hand C major chord
        ScoreNote(8, 16, 36, "RH", 90),  # C2
        ScoreNote(8, 16, 43, "RH", 85),  # G2
        ScoreNote(8, 16, 60, "RH", 85),  # C4
        ScoreNote(8, 16, 64, "RH", 85),  # E4
        ScoreNote(8, 16, 67, "RH", 85),  # G4
    ]
    hand_notes, stats = split_hands_dp(arp_notes, "A", "major")
    assert check_playability(hand_notes, max_lh_notes=5) == [], check_playability(hand_notes, max_lh_notes=5)

    # Verify homophonic per-hand single voice (no overlapping onsets within the same hand)
    for stf in ("LH", "RH"):
        by_on: dict[int, set[int]] = {}
        for n in hand_notes:
            if n.staff == stf:
                by_on.setdefault(n.slot_on, set()).add(n.slot_off)
        onsets = sorted(by_on)
        for i, on in enumerate(onsets):
            assert len(by_on[on]) == 1, f"{stf} onset {on} has mixed durations: {by_on[on]}"
            off = next(iter(by_on[on]))
            if i + 1 < len(onsets):
                assert off <= onsets[i + 1], f"{stf} overlap {on}..{off} vs next {onsets[i + 1]}"

    chord_lh = sorted(n.midi for n in hand_notes if n.slot_on == 8 and n.staff == "LH")
    chord_rh = sorted(n.midi for n in hand_notes if n.slot_on == 8 and n.staff == "RH")
    assert chord_lh == [36, 43] and chord_rh == [60, 64, 67], (chord_lh, chord_rh)

    arp_rh_count = sum(1 for n in hand_notes if 0 <= n.slot_on < 8 and n.midi >= 57 and n.staff == "RH")
    assert arp_rh_count == 4, f"Expected all 4 arpeggio notes in RH, got {arp_rh_count}"

    # Mutation: inject hand crossing -> checker must catch it
    bad = list(hand_notes) + [ScoreNote(0, 4, 72, "LH", 80)]
    kinds = {v["kind"] for v in check_playability(bad)}
    assert "cross_hands" in kinds, kinds
    return f"split={stats['lh_notes']}LH/{stats['rh_notes']}RH, violations=0, cross mutation caught"


def _test_4_piano_solo_engrave_roundtrip() -> str:
    measures = [
        MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, ""),
        MeasureInfo(1, 2.0, 4.0, 16, 32, 0, 0, 4, 4, ""),
    ]
    bp = SongBlueprint(
        song_id="solo-test",
        title="Solo Piano Test",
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
    piano_notes = [
        ScoreNote(0, 8, 60, "RH", 80, spelling=("C", 0, 4)),
        ScoreNote(8, 16, 66, "RH", 80, spelling=("F", 1, 4)),  # F#4
        ScoreNote(16, 24, 67, "RH", 80, spelling=("G", 0, 4)),
        ScoreNote(12, 20, 48, "LH", 85, spelling=("C", 0, 3)),  # Cross-barline tied chord
        ScoreNote(12, 20, 55, "LH", 82, spelling=("G", 0, 3)),
    ]
    score, logical = build_piano_solo_score(bp, piano_notes)
    with tempfile.TemporaryDirectory() as td:
        xml = Path(td) / "solo.musicxml"
        mid = Path(td) / "solo.mid"
        export_musicxml_and_midi(score, xml, mid)
        txt = xml.read_text(encoding="utf-8")
        assert "Solo Piano Test" in txt and "Music21 Fragment" not in txt
        assert 'type="start"' in txt and 'type="stop"' in txt, "Missing LH cross-barline tie"
        voices = [int(v) for v in re.findall(r"<voice>(\d+)</voice>", txt)]
        assert max(voices) <= 2, f"Expected single voice per staff (max<=2), got {max(voices)}"
        accs = re.findall(r"<accidental>[^<]+</accidental>", txt)
        assert accs == ["<accidental>sharp</accidental>"], f"Unexpected accidentals: {accs}"
        rt = verify_roundtrip(xml, mid, logical, bpm=120.0)
        assert rt["ok"], rt
    return "2-staff title/ties/max_voice<=2/zero-spurious-naturals/round-trip PASS"


def _test_5_e2e_synthetic_determinism() -> str:
    measures = [
        MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, ""),
        MeasureInfo(1, 2.0, 4.0, 16, 32, 0, 0, 4, 4, ""),
    ]
    bp = SongBlueprint(
        song_id="SYNTH_A",
        title="Synthetic Track A",
        audio_path=None,
        bpm=120.0,
        meter_num=4,
        meter_den=4,
        key_tonic="A",
        key_mode="major",
        measures=measures,
        vocal_notes=[],
        ins_notes=[],
        chords=[],
        sections=[],
    )
    raw = [
        {"start_s": 0.0, "end_s": 1.0, "pitch_midi": 45, "velocity": 85},
        {"start_s": 0.0, "end_s": 0.5, "pitch_midi": 64, "velocity": 80},
        {"start_s": 0.5, "end_s": 1.0, "pitch_midi": 61, "velocity": 78},
        {"start_s": 1.5, "end_s": 2.5, "pitch_midi": 57, "velocity": 82},
    ]
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        rep1 = build_track_a_from_notes(
            bp, raw, out,
            sep_info={"mode": "none", "model": None, "rms_ratio": 1.0, "warnings": []},
            transkun_stats={"raw_notes": 4, "kept_notes": 4, "dropped_velocity": 0,
                            "dropped_duration": 0, "dropped_range": 0, "n_pedal_events": 0, "pedal_down_ratio": 0.0},
            grid_source="synthetic", key_margin=0.25, no_pdf=True, no_wav=True,
        )
        assert rep1["violations"] == [], rep1["violations"]
        assert rep1["roundtrip"]["piano"]["ok"], rep1["roundtrip"]["piano"]
        r1 = (out / "SYNTH_A" / "report.json").read_bytes()
        m1 = (out / "SYNTH_A" / "proofread.md").read_bytes()
        build_track_a_from_notes(
            bp, raw, out,
            sep_info={"mode": "none", "model": None, "rms_ratio": 1.0, "warnings": []},
            transkun_stats={"raw_notes": 4, "kept_notes": 4, "dropped_velocity": 0,
                            "dropped_duration": 0, "dropped_range": 0, "n_pedal_events": 0, "pedal_down_ratio": 0.0},
            grid_source="synthetic", key_margin=0.25, no_pdf=True, no_wav=True,
        )
        assert (out / "SYNTH_A" / "report.json").read_bytes() == r1
        assert (out / "SYNTH_A" / "proofread.md").read_bytes() == m1
    return "e2e violations=0 + round-trip PASS + deterministic JSON/MD"


def run_self_test() -> int:
    tests = [
        ("1 K-S key estimator", _test_1_ks_key_estimator),
        ("2 Half-speed beat grid guard", _test_2_half_speed_beat_grid_guard),
        ("3 DP two-hand split", _test_3_dp_hand_split),
        ("4 Piano solo engrave & round-trip", _test_4_piano_solo_engrave_roundtrip),
        ("5 E2E synthetic & determinism", _test_5_e2e_synthetic_determinism),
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
