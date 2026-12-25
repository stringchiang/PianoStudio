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


def _test_4_white_key_transpose_and_slash_chords() -> str:
    from pianosheet.chords import parse_harte_chord
    from pianosheet.common import ChordEvent, SectionMarker
    from pianosheet.simplify import (
        PROFILE_LIMITS,
        compute_white_key_shift,
        simplify_solo,
        transpose_notes_and_chords,
    )

    assert compute_white_key_shift("E", "major") == ("C", "major", -4)
    assert compute_white_key_shift("F#", "minor") == ("A", "minor", 3)
    assert compute_white_key_shift("F#", "major") == ("C", "major", 6)

    # Slash chord E/G# transposed from E major -> C major (-4) becomes C/E
    ch_e_gs = parse_harte_chord("E/3", "E", "major")
    ce = ChordEvent(slot=0, measure_index=0, chord=ch_e_gs, respec_root="E", respec_bass="G#")
    ns = [ScoreNote(0, 8, 64, "RH", 80), ScoreNote(0, 8, 68, "RH", 80)]
    t_ns, t_ch = transpose_notes_and_chords(ns, [ce], "E", "major", "C", "major", -4)
    assert [n.midi for n in t_ns] == [60, 64], [n.midi for n in t_ns]
    assert t_ch[0].respec_root == "C" and t_ch[0].respec_bass == "E", t_ch[0]
    assert "##" not in t_ch[0].respec_root and "bb" not in t_ch[0].respec_root

    # Review Focus #2: F# major (+6) solo_novice keeps RH in [60..79] and LH in [36..52]
    measures = [MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, "verse")]
    ch_fs = parse_harte_chord("F#", "F#", "major")
    bp = SongBlueprint(
        song_id="fs-test",
        title="F# Test",
        audio_path=None,
        bpm=120.0,
        meter_num=4,
        meter_den=4,
        key_tonic="F#",
        key_mode="major",
        measures=measures,
        vocal_notes=[
            ScoreNote(0, 4, 75, "Vocal", 85),  # +6 -> 81 (>79!) must wrap to octave down
            ScoreNote(4, 8, 78, "Vocal", 85),  # +6 -> 84 (>79!)
            ScoreNote(8, 16, 73, "Vocal", 85),
        ],
        ins_notes=[],
        chords=[ChordEvent(0, 0, ch_fs, "F#", None)],
        sections=[SectionMarker(0, "Verse")],
    )
    out_n, out_ch, t_ton, t_mod, shift, src = simplify_solo(bp, None, level="novice", key_mode="c_am")
    assert (t_ton, t_mod, shift, src) == ("C", "major", 6, "track_b_vocal"), (t_ton, t_mod, shift, src)
    assert out_ch[0].respec_root == "C"
    rh = [n for n in out_n if n.staff == "RH"]
    lh = [n for n in out_n if n.staff == "LH"]
    assert rh and all(60 <= n.midi <= 79 for n in rh), [n.midi for n in rh]
    assert lh and all(36 <= n.midi <= 52 for n in lh), [n.midi for n in lh]
    assert check_playability(out_n, **PROFILE_LIMITS["solo_novice"]) == []
    return "E->C(-4), F#m->Am(+3), F#->C(+6), E/G#->C/E, solo registers clamped"


def _test_5_four_profiles_limits_and_mutations() -> str:
    from pianosheet.chords import parse_harte_chord
    from pianosheet.common import ChordEvent, SectionMarker
    from pianosheet.simplify import PROFILE_LIMITS, simplify_accomp, simplify_solo

    measures = [
        MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, "verse"),
        MeasureInfo(1, 2.0, 4.0, 16, 32, 0, 0, 4, 4, "chorus"),
    ]
    # Rich 2-voice Track A style input with 16th runs & wide octaves
    rich_notes = [
        ScoreNote(0, 8, 36, "LH", 80), ScoreNote(0, 8, 48, "LH", 80),  # C2+C3 octave
        ScoreNote(0, 4, 60, "RH", 85), ScoreNote(0, 4, 64, "RH", 85),
        ScoreNote(0, 4, 67, "RH", 85), ScoreNote(0, 4, 72, "RH", 90),  # span 12
        ScoreNote(1, 2, 62, "RH", 70),  # 16th fill
        ScoreNote(3, 4, 65, "RH", 70),  # 16th fill
        ScoreNote(4, 8, 67, "RH", 85, voice=1),
        ScoreNote(4, 5, 64, "RH", 75, voice=2),
        ScoreNote(5, 6, 62, "RH", 75, voice=2),
        ScoreNote(16, 24, 43, "LH", 80), ScoreNote(16, 24, 50, "LH", 80),
        ScoreNote(16, 24, 59, "RH", 85), ScoreNote(16, 24, 62, "RH", 85), ScoreNote(16, 24, 67, "RH", 90),
    ]
    # accomp_novice
    an = simplify_accomp(rich_notes, measures, "C", "major", level="novice")
    assert an and all(n.voice == 1 for n in an)
    assert all(n.slot_on % 4 == 0 for n in an), [n.slot_on for n in an]
    assert check_playability(an, **PROFILE_LIMITS["accomp_novice"]) == [], check_playability(an, **PROFILE_LIMITS["accomp_novice"])

    # accomp_beginner
    ab = simplify_accomp(rich_notes, measures, "C", "major", level="beginner")
    assert ab and all(n.voice == 1 for n in ab)
    assert all(n.slot_on % 2 == 0 for n in ab), [n.slot_on for n in ab]
    assert check_playability(ab, **PROFILE_LIMITS["accomp_beginner"]) == [], check_playability(ab, **PROFILE_LIMITS["accomp_beginner"])

    # solo_novice & solo_beginner with Verse + Chorus
    ch_c = parse_harte_chord("C", "C", "major")
    ch_g = parse_harte_chord("G", "C", "major")
    bp = SongBlueprint(
        song_id="solo-prof",
        title="Solo Profile Test",
        audio_path=None,
        bpm=120.0,
        meter_num=4,
        meter_den=4,
        key_tonic="C",
        key_mode="major",
        measures=measures,
        vocal_notes=[
            ScoreNote(0, 4, 64, "Vocal", 85),
            ScoreNote(4, 5, 65, "Vocal", 75),  # 16th micro-note
            ScoreNote(5, 8, 67, "Vocal", 85),
            ScoreNote(16, 20, 67, "Vocal", 88),
            ScoreNote(20, 24, 69, "Vocal", 88),
            ScoreNote(24, 32, 72, "Vocal", 90),
        ],
        ins_notes=[],
        chords=[
            ChordEvent(0, 0, ch_c, "C", None),
            ChordEvent(16, 1, ch_g, "G", None),
        ],
        sections=[SectionMarker(0, "Verse"), SectionMarker(1, "Chorus")],
    )
    sn, *_ = simplify_solo(bp, None, level="novice")
    assert sn and all(n.voice == 1 for n in sn)
    assert check_playability(sn, **PROFILE_LIMITS["solo_novice"]) == []

    sb, *_ = simplify_solo(bp, None, level="beginner")
    assert sb and all(n.voice == 1 for n in sb)
    assert check_playability(sb, **PROFILE_LIMITS["solo_beginner"]) == []
    lh_verse = sum(1 for n in sb if n.staff == "LH" and 0 <= n.slot_on < 16)
    lh_chorus = sum(1 for n in sb if n.staff == "LH" and 16 <= n.slot_on < 32)
    assert lh_chorus >= lh_verse, (lh_verse, lh_chorus)
    return f"4 profiles PASS (voice=1, viol=0, verse_lh={lh_verse}, chorus_lh={lh_chorus})"


def _test_6_solo_pure_piano_fallback() -> str:
    import json
    import pretty_midi
    from pianosheet.simplify import generate_variant

    with tempfile.TemporaryDirectory() as td:
        r_root = Path(td) / "results"
        sid = "pure-piano-demo"
        ta_dir = r_root / "v2-track-a" / sid
        ta_dir.mkdir(parents=True)
        # Create minimal stage0 JSON beats
        stage0 = r_root / f"{sid}.json"
        stage0.write_text(
            json.dumps(
                {
                    "beats": [i * 0.5 for i in range(17)],
                    "downbeats": [0.0, 2.0, 4.0, 6.0],
                }
            ),
            encoding="utf-8",
        )
        # Create minimal raw_transkun.mid (no ss2 dir!)
        pm = pretty_midi.PrettyMIDI(initial_tempo=120.0)
        inst = pretty_midi.Instrument(program=0)
        for t, p in [(0.0, 45), (0.0, 64), (0.5, 69), (1.0, 72), (2.0, 41), (2.0, 65), (3.0, 69)]:
            inst.notes.append(pretty_midi.Note(velocity=85, pitch=p, start=t, end=t + 0.45))
        pm.instruments.append(inst)
        pm.write(str(ta_dir / "raw_transkun.mid"))

        rep = generate_variant(
            song_id=sid,
            profile="solo_novice",
            key_mode="original",
            fingering=True,
            results_root=r_root,
            stage0_json=stage0,
            no_pdf=True,
            no_wav=True,
        )
        assert rep["solo_source"] == "track_a_topline", rep
        assert rep["violations"] == [], rep["violations"]
        assert rep["roundtrip"]["piano"]["ok"] is True, rep["roundtrip"]
        assert (r_root / "v2-variants" / sid / "solo_novice__original__f1" / f"{sid}.piano.musicxml").is_file()
    return "pure-piano fallback -> track_a_topline, viol=0, rt=True"


def _test_7_variant_key_aliasing_and_cache() -> str:
    import json
    from pianosheet.simplify import (
        default_fingering_for_profile,
        generate_variant,
        make_variant_key,
    )

    assert make_variant_key("solo_novice", "c_am", True) == "solo_novice__c_am__f1"
    assert make_variant_key("original", "original", False) == "original__original__f0"
    assert default_fingering_for_profile("original") is False
    assert all(
        default_fingering_for_profile(p) is True
        for p in ("accomp_novice", "accomp_beginner", "solo_novice", "solo_beginner")
    )

    with tempfile.TemporaryDirectory() as td:
        r_root = Path(td) / "results"
        sid = "alias-demo"
        ta_dir = r_root / "v2-track-a" / sid
        ta_dir.mkdir(parents=True)
        (ta_dir / "report.json").write_text(
            json.dumps(
                {
                    "song_id": sid,
                    "title": "Alias Demo",
                    "key": "E major",
                    "meter": "4/4",
                    "bpm": 80,
                    "violations": [],
                    "roundtrip": {"piano": {"ok": True}},
                    "outputs": {},
                }
            ),
            encoding="utf-8",
        )
        rep = generate_variant(
            song_id=sid,
            profile="original",
            key_mode="original",
            fingering=False,
            results_root=r_root,
        )
        assert rep.get("aliased_track_a") is True, rep
        assert rep["variant_key"] == "original__original__f0"
        assert not (r_root / "v2-variants").exists(), "Alias should not duplicate files"
    return "key format + defaults + original__original__f0 alias verified"


def _test_8_review_fixes_regression() -> str:
    from pianosheet.chords import parse_harte_chord
    from pianosheet.common import ChordEvent, SectionMarker
    from pianosheet.fingering import assign_fingerings
    from pianosheet.simplify import PROFILE_LIMITS, simplify_accomp, simplify_solo

    # Fix #3a: off-grid chord shifted by 1 sixteenth snaps ALL tones together (not just first)
    measures = [MeasureInfo(0, 0.0, 2.0, 0, 16, 0, 0, 4, 4, "chorus")]
    off_chord = [
        ScoreNote(1, 5, 60, "RH", 80),
        ScoreNote(1, 5, 64, "RH", 80),
        ScoreNote(1, 5, 67, "RH", 90),
    ]
    an = simplify_accomp(off_chord, measures, "C", "major", level="novice")
    assert len(an) == 2 and {n.midi for n in an} == {64, 67}, an

    # Fix #3b: accomp_beginner filters odd 16th passing fills instead of promoting them
    with_16th = [
        ScoreNote(0, 4, 60, "RH", 80),
        ScoreNote(1, 2, 62, "RH", 70),  # odd 16th fill
        ScoreNote(4, 8, 64, "RH", 80),
    ]
    ab = simplify_accomp(with_16th, measures, "C", "major", level="beginner")
    assert all(n.midi != 62 for n in ab), ab

    # Fix #4: solo_beginner over slash chord C/E must NOT play dissonant B natural in LH
    ch_ce = parse_harte_chord("C/3", "C", "major")
    bp = SongBlueprint(
        song_id="slash-solo",
        title="Slash Solo",
        audio_path=None,
        bpm=120.0,
        meter_num=4,
        meter_den=4,
        key_tonic="C",
        key_mode="major",
        measures=measures,
        vocal_notes=[ScoreNote(0, 8, 72, "Vocal", 85)],
        ins_notes=[],
        chords=[ChordEvent(0, 0, ch_ce, "C", "E")],
        sections=[SectionMarker(0, "Chorus")],
    )
    sn, *_ = simplify_solo(bp, None, level="beginner")
    lh_pcs = {n.midi % 12 for n in sn if n.staff == "LH"}
    assert 11 not in lh_pcs, f"Dissonant B natural found in C/E chorus LH: {lh_pcs}"
    assert check_playability(sn, **PROFILE_LIMITS["solo_beginner"]) == []

    # Fix #6: same-MIDI unison across two overlapping voices shares one finger
    uni = [
        ScoreNote(0, 8, 64, "RH", 80, voice=1),
        ScoreNote(0, 4, 64, "RH", 80, voice=2),
        ScoreNote(4, 8, 67, "RH", 85, voice=2),
    ]
    out_u = assign_fingerings(uni)
    assert out_u[0].fingering == out_u[1].fingering and out_u[0].fingering in {1, 2, 3, 4, 5}, out_u
    return "off-grid chord snap + 16th filter + C/E bass tone + unison fingering PASS"


def run_self_test() -> int:
    tests = [
        ("1 Playability limits & fingering XML", _test_1_playability_and_fingering_xml),
        ("2 DP fingering scale & chords", _test_2_dp_fingering_scale_and_chords),
        ("3 DP fingering 2-voice no collision", _test_3_fingering_2voice_no_collision),
        ("4 White-key transpose & slash chords", _test_4_white_key_transpose_and_slash_chords),
        ("5 Four profiles limits & mutations", _test_5_four_profiles_limits_and_mutations),
        ("6 Pure-piano solo topline fallback", _test_6_solo_pure_piano_fallback),
        ("7 Variant keys, defaults & aliasing", _test_7_variant_key_aliasing_and_cache),
        ("8 Review fixes regression", _test_8_review_fixes_regression),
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
