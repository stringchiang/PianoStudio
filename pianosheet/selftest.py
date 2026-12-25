"""Self-tests with teeth (mutation checks) for PianoSheet v2 Track B."""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

from pianosheet.arrange import arrange_accompaniment, check_playability
from pianosheet.audio_render import compute_sync_shift_s
from pianosheet.chords import make_pitch, parse_harte_chord, spell_pc_name_in_key
from pianosheet.common import (
    ChordEvent,
    MeasureInfo,
    ScoreNote,
    SectionMarker,
    SongBlueprint,
)
from pianosheet.engrave import (
    build_leadsheet_score,
    export_musicxml_and_midi,
    verify_roundtrip,
)
from pianosheet.track_b import build_track_b_from_blueprint

ALL_SS2_LABELS = [
    "A:7", "A:maj", "A:maj/3", "A:min", "A:min7", "A:sus4(b7)",
    "Ab:aug", "Ab:maj/2", "Ab:maj7", "B:maj", "B:min", "B:min7",
    "Bb:maj/2", "C#:min/5", "C:7", "C:maj", "C:maj/2", "C:maj6",
    "C:maj7", "C:maj7/3", "D:7/3", "D:maj", "D:maj7", "D:min",
    "D:min7", "E:7/b7", "E:maj", "E:maj/2", "E:maj/3", "E:maj/5",
    "E:min", "E:min7", "F#:min", "F#:min/5", "F#:min7", "F:maj",
    "F:maj/2", "F:maj7", "F:min", "F:min7", "G#:min", "G:7",
    "G:maj", "G:maj7", "G:min/5", "G:min7", "G:sus4", "G:sus4(b7)",
    "Gb:7", "Gb:aug", "N",
]


def _test_1_harte_parser() -> str:
    for sym in ALL_SS2_LABELS:
        p = parse_harte_chord(sym, key_tonic="A", key_mode="major")
        if sym == "N":
            assert p.is_rest
        else:
            assert not p.is_rest and p.root_pc in range(12) and p.bass_pc in range(12), p
    # Specific slash chord checks
    cs_gs = parse_harte_chord("C#:min/5", key_tonic="A", key_mode="major")
    assert cs_gs.bass_pc == 8 and spell_pc_name_in_key(cs_gs.bass_pc, "A", "major") == "G#", cs_gs
    f_g = parse_harte_chord("F:maj/2", key_tonic="C", key_mode="major")
    assert f_g.bass_pc == 7 and f_g.bass_name == "G", f_g
    # Double-flat / double-sharp regression checks (taeyang-nun-ko-ib Bbb:maj6)
    bbb = parse_harte_chord("Bbb:maj6", key_tonic="C", key_mode="major")
    assert bbb.root_pc == 9 and bbb.root_name == "A" and bbb.music21_kind == "major-sixth", bbb
    fss = parse_harte_chord("F##:min/5", key_tonic="A", key_mode="major")
    assert fss.root_pc == 7 and fss.bass_pc == 2, fss
    ebb = parse_harte_chord("Ebb:7/b7", key_tonic="C", key_mode="major")
    assert ebb.root_pc == 2 and ebb.bass_pc == 0, ebb
    for sym in (
        "A:min", "A:min7", "Ab:maj", "Bb:min", "Bbb:maj6", "C:7/b7", "C:maj",
        "C:maj/5", "Db:maj", "Db:maj/5", "E:7", "E:maj", "E:maj/3", "F:maj",
        "F:maj7/3", "F:min", "F:min/5", "F:min/b3", "F:min6", "F:min7/b3",
        "G:maj/3", "Gb:maj", "Gb:min6",
    ):
        p = parse_harte_chord(sym, key_tonic="C", key_mode="major")
        assert not p.is_rest and p.root_pc in range(12) and p.bass_pc in range(12), p
    # Mutation: invalid chord label must raise
    raised = False
    try:
        parse_harte_chord("H:invalid")
    except Exception:
        raised = True
    assert raised, "Parser failed to reject invalid chord label"
    return f"{len(ALL_SS2_LABELS)}/51 + double-accidental + 23 taeyang labels parsed + invalid rejected"


def _test_2_zero_spurious_naturals() -> str:
    from music21 import clef, key, meter, note, pitch, stream, tempo  # type: ignore

    def render_xml_accidentals(use_buggy_zero: bool) -> list[str]:
        s = stream.Score()
        p = stream.Part()
        m = stream.Measure(number=1)
        m.insert(0, clef.TrebleClef())
        m.insert(0, meter.TimeSignature("4/4"))
        m.insert(0, key.Key("C", "major"))
        m.insert(0, tempo.MetronomeMark(number=112))
        specs = [("C", 0, 4, 60), ("F", 1, 4, 66), ("F", 0, 4, 65), ("G", 0, 4, 67)]
        for idx, (st, al, oc, midi) in enumerate(specs):
            if use_buggy_zero:
                pt = pitch.Pitch(step=st, accidental=al, octave=oc)
            else:
                pt = make_pitch(midi, (st, al, oc))
            m.insert(float(idx), note.Note(pt, quarterLength=1.0))
        p.append(m)
        if not use_buggy_zero:
            p.makeAccidentals(inPlace=True)
        s.append(p)
        with tempfile.TemporaryDirectory() as td:
            xml = Path(td) / "acc.musicxml"
            s.write("musicxml", fp=str(xml))
            return re.findall(r"<accidental>[^<]+</accidental>", xml.read_text(encoding="utf-8"))

    clean = render_xml_accidentals(use_buggy_zero=False)
    assert clean == ["<accidental>sharp</accidental>", "<accidental>natural</accidental>"], clean

    # Verify root-cause Pitch invariant: make_pitch omits Accidental when alter==0,
    # while passing accidental=0 attaches a natural Accidental object (spurious naturals in Stage 2).
    clean_p = make_pitch(60, ("C", 0, 4))
    buggy_p = pitch.Pitch(step="C", accidental=0, octave=4)
    assert clean_p.accidental is None, f"make_pitch attached accidental: {clean_p.accidental!r}"
    assert buggy_p.accidental is not None, "Mutation expected accidental=0 to attach Accidental"
    return f"clean XML={len(clean)} accidentals, Pitch(alter=0).accidental=None (vs buggy {buggy_p.accidental.name})"


def _test_3_cross_barline_tie_roundtrip() -> str:
    measures = [
        MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, "verse"),
        MeasureInfo(1, 2.0, 4.0, 16, 32, 0, 0, 4, 4, "verse"),
    ]
    # Note spanning beat 4 of m1 across barline into beat 1 of m2 (slot 12..20)
    bp = SongBlueprint(
        song_id="tie-test",
        title="Tie Test",
        audio_path=None,
        bpm=120.0,
        meter_num=4,
        meter_den=4,
        key_tonic="C",
        key_mode="major",
        measures=measures,
        vocal_notes=[ScoreNote(12, 20, 67, staff="Vocal", velocity=90)],
        ins_notes=[],
        chords=[ChordEvent(0, 0, parse_harte_chord("C:maj"), "C", None)],
        sections=[SectionMarker(0, "Verse")],
    )
    score, logical = build_leadsheet_score(bp)
    with tempfile.TemporaryDirectory() as td:
        xml = Path(td) / "tie.musicxml"
        mid = Path(td) / "tie.mid"
        export_musicxml_and_midi(score, xml, mid)
        txt = xml.read_text(encoding="utf-8")
        assert 'type="start"' in txt and 'type="stop"' in txt, "Missing cross-barline tie tags"
        rt = verify_roundtrip(xml, mid, logical, bpm=120.0)
        assert rt["ok"], rt

        # Mutation: strip tie tags from XML -> roundtrip must fail (2 separate notes instead of 1)
        broken_xml = Path(td) / "tie_broken.musicxml"
        broken_xml.write_text(re.sub(r"<tie [^>]+/>", "", re.sub(r"<tied [^>]+/>", "", txt)), encoding="utf-8")
        rt_bad = verify_roundtrip(broken_xml, mid, logical, bpm=120.0)
        assert not rt_bad["musicxml"]["ok"], "Mutation removing ties should fail MusicXML round-trip"
    return "tie start/stop present + stripTies/MIDI round-trip PASS + mutation caught"


def _test_4_arrange_and_playability() -> str:
    measures = [
        MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, "verse"),
        MeasureInfo(1, 2.0, 4.0, 16, 32, 0, 0, 4, 4, "chorus"),
    ]
    bp = SongBlueprint(
        song_id="arr-test",
        title="Arrange Test",
        audio_path=None,
        bpm=120.0,
        meter_num=4,
        meter_den=4,
        key_tonic="A",
        key_mode="major",
        measures=measures,
        vocal_notes=[ScoreNote(0, 8, 69, staff="Vocal")],
        ins_notes=[],
        chords=[
            ChordEvent(0, 0, parse_harte_chord("C#:min/5", "A", "major"), "C#", "G#"),
            ChordEvent(16, 1, parse_harte_chord("F#:min", "A", "major"), "F#", None),
        ],
        sections=[SectionMarker(0, "Verse"), SectionMarker(1, "Chorus")],
    )
    notes = arrange_accompaniment(bp)
    assert notes, "No accompaniment notes generated"
    assert check_playability(notes) == [], check_playability(notes)

    # Verify slash bass G# (pc=8) is actually in measure 0 LH
    m0_lh_pcs = {n.midi % 12 for n in notes if n.staff == "LH" and 0 <= n.slot_on < 16}
    assert 8 in m0_lh_pcs, f"Slash bass G# missing from LH: {m0_lh_pcs}"

    # Verify chorus texture differs from verse texture
    verse_cnt = sum(1 for n in notes if 0 <= n.slot_on < 16)
    chorus_cnt = sum(1 for n in notes if 16 <= n.slot_on < 32)
    assert chorus_cnt != verse_cnt, f"Verse and chorus should differ ({verse_cnt} vs {chorus_cnt})"

    # Mutation: inject hand crossing + span > 12 -> checker must catch both
    bad_notes = list(notes) + [
        ScoreNote(0, 4, 76, staff="LH"),
        ScoreNote(0, 4, 60, staff="RH"),
        ScoreNote(0, 4, 80, staff="RH"),
    ]
    kinds = {v["kind"] for v in check_playability(bad_notes)}
    assert "cross_hands" in kinds and "rh_span" in kinds, kinds
    return f"violations=0, slash G# in LH, verse={verse_cnt} vs chorus={chorus_cnt}, mutations caught"


def _test_5_sync_shift_math() -> str:
    # Pickup bar like Adele: start=0.01s, end=0.83s, active=8 slots (leading_rest=8 slots)
    m_pickup = MeasureInfo(0, 0.01, 0.83, 0, 16, 8, 0, 2, 4, "intro")
    shift = compute_sync_shift_s(m_pickup)
    # Leading rest of 8 slots equals active 8 slots (0.82s), so shift should be ~ -0.81s
    assert abs(shift - (0.01 - 0.82)) < 0.01, f"Unexpected pickup shift: {shift}"

    # Zero-pickup bar like Rihanna: start=0.04s, leading_rest=0
    m_zero = MeasureInfo(0, 0.04, 2.19, 0, 16, 0, 0, 4, 4, "intro")
    assert abs(compute_sync_shift_s(m_zero) - 0.04) < 1e-6
    return f"pickup shift={shift:.3f}s, zero-pickup shift=0.040s"


def _test_6_e2e_synthetic_and_determinism() -> str:
    measures = [
        MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, "intro"),
        MeasureInfo(1, 2.0, 4.0, 16, 32, 0, 0, 4, 4, "verse"),
        MeasureInfo(2, 4.0, 6.0, 32, 48, 0, 0, 4, 4, "chorus"),
    ]
    bp = SongBlueprint(
        song_id="SYNTH_B",
        title="Synthetic Pop Song",
        audio_path=None,
        bpm=120.0,
        meter_num=4,
        meter_den=4,
        key_tonic="A",
        key_mode="major",
        measures=measures,
        vocal_notes=[
            ScoreNote(16, 20, 64, staff="Vocal"),
            ScoreNote(20, 28, 61, staff="Vocal"),
            ScoreNote(28, 36, 69, staff="Vocal"),  # Cross-barline verse -> chorus
        ],
        ins_notes=[
            ScoreNote(0, 4, 57, staff="RH"),
            ScoreNote(4, 8, 61, staff="RH"),
            ScoreNote(8, 12, 64, staff="RH"),
            ScoreNote(12, 16, 61, staff="RH"),
        ],
        chords=[
            ChordEvent(0, 0, parse_harte_chord("A:maj", "A", "major"), "A", None),
            ChordEvent(16, 1, parse_harte_chord("C#:min/5", "A", "major"), "C#", "G#"),
            ChordEvent(32, 2, parse_harte_chord("D:maj", "A", "major"), "D", None),
        ],
        sections=[
            SectionMarker(0, "Intro"),
            SectionMarker(1, "Verse"),
            SectionMarker(2, "Chorus"),
        ],
    )
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        rep1 = build_track_b_from_blueprint(bp, out, no_pdf=True, no_wav=True)
        assert rep1["violations"] == [], rep1["violations"]
        assert rep1["roundtrip"]["leadsheet"]["ok"], rep1["roundtrip"]["leadsheet"]
        assert rep1["roundtrip"]["piano"]["ok"], rep1["roundtrip"]["piano"]
        xml_txt = (out / "SYNTH_B" / "SYNTH_B.piano.musicxml").read_text(encoding="utf-8")
        assert "Synthetic Pop Song" in xml_txt and "Music21 Fragment" not in xml_txt
        r1 = (out / "SYNTH_B" / "report.json").read_bytes()
        m1 = (out / "SYNTH_B" / "proofread.md").read_bytes()

        build_track_b_from_blueprint(bp, out, no_pdf=True, no_wav=True)
        assert (out / "SYNTH_B" / "report.json").read_bytes() == r1
        assert (out / "SYNTH_B" / "proofread.md").read_bytes() == m1
    return "e2e title/ties/round-trip PASS + violations=0 + deterministic JSON/MD"


def _test_7_mixed_meter() -> str:
    measures = [
        MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, "verse"),
        MeasureInfo(1, 2.0, 3.0, 16, 24, 0, 0, 2, 4, "chorus"),
        MeasureInfo(2, 3.0, 5.0, 24, 40, 0, 0, 4, 4, "chorus"),
    ]
    bp = SongBlueprint(
        song_id="mixed-meter",
        title="Mixed Meter Test",
        audio_path=None,
        bpm=120.0,
        meter_num=4,
        meter_den=4,
        key_tonic="C",
        key_mode="major",
        measures=measures,
        vocal_notes=[
            ScoreNote(0, 16, 60, staff="Vocal"),
            ScoreNote(16, 24, 64, staff="Vocal"),
            ScoreNote(24, 40, 67, staff="Vocal"),
        ],
        ins_notes=[],
        chords=[
            ChordEvent(0, 0, parse_harte_chord("C:maj"), "C", None),
            ChordEvent(16, 1, parse_harte_chord("Bbb:maj6", "C", "major"), "A", None),
            ChordEvent(24, 2, parse_harte_chord("G:maj"), "G", None),
        ],
        sections=[SectionMarker(0, "Verse"), SectionMarker(1, "Chorus")],
    )
    score, logical = build_leadsheet_score(bp)
    with tempfile.TemporaryDirectory() as td:
        xml = Path(td) / "mm.musicxml"
        mid = Path(td) / "mm.mid"
        export_musicxml_and_midi(score, xml, mid)
        txt = xml.read_text(encoding="utf-8")
        assert "<beats>2</beats>" in txt, "Missing mid-song 2/4 time signature"
        rt = verify_roundtrip(xml, mid, logical, bpm=120.0)
        assert rt["ok"], rt
    return "4/4 -> 2/4 -> 4/4 MusicXML/MIDI round-trip PASS"


def run_self_test() -> int:
    tests = [
        ("1 Harte parser", _test_1_harte_parser),
        ("2 Zero spurious naturals", _test_2_zero_spurious_naturals),
        ("3 Cross-barline tie round-trip", _test_3_cross_barline_tie_roundtrip),
        ("4 Accompaniment & playability", _test_4_arrange_and_playability),
        ("5 Sync shift math", _test_5_sync_shift_math),
        ("6 E2E synthetic & determinism", _test_6_e2e_synthetic_and_determinism),
        ("7 Mixed meter 4/4->2/4->4/4", _test_7_mixed_meter),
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
