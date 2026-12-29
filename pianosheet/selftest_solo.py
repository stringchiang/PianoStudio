"""Self-tests with teeth for Route A solo piano arrangement, metrics, caching, and lyrics."""
from __future__ import annotations

import math
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from pianosheet.chords import parse_harte_chord
from pianosheet.common import (
    ChordEvent,
    MeasureInfo,
    PianoSheetError,
    ScoreNote,
    SectionMarker,
    SongBlueprint,
)


def _mk_measures(n: int, bar_slots: int = 16, bar_s: float = 2.0, m_num: int = 4, m_den: int = 4, structures: dict[int, str] | None = None) -> list[MeasureInfo]:
    out: list[MeasureInfo] = []
    for i in range(n):
        sec = (structures or {}).get(i, "")
        out.append(MeasureInfo(i, i * bar_s, (i + 1) * bar_s, i * bar_slots, (i + 1) * bar_slots, 0, 0, m_num, m_den, sec))
    return out


def _mk_chord(slot: int, m_idx: int, label: str = "C:maj") -> ChordEvent:
    ch = parse_harte_chord(label)
    return ChordEvent(slot, m_idx, ch, ch.root_name, ch.bass_name, "detected")


def _mk_bp(
    song_id: str,
    measures: list[MeasureInfo],
    vocal_notes: list[ScoreNote] | None = None,
    ins_notes: list[ScoreNote] | None = None,
    chords: list[ChordEvent] | None = None,
    sections: list[SectionMarker] | None = None,
    tonic: str = "C",
    mode: str = "major",
    audio_path: Path | None = None,
) -> SongBlueprint:
    m0 = measures[0]
    return SongBlueprint(
        song_id=song_id,
        title=song_id,
        audio_path=audio_path,
        bpm=120.0,
        meter_num=m0.meter_num,
        meter_den=m0.meter_den,
        key_tonic=tonic,
        key_mode=mode,
        measures=measures,
        vocal_notes=list(vocal_notes or []),
        ins_notes=list(ins_notes or []),
        chords=list(chords or []),
        sections=list(sections or []),
    )


def _write_wav(path: Path, data: np.ndarray, sr: int = 22050) -> Path:
    sf.write(str(path), data.astype(np.float32), sr, subtype="PCM_16")
    return path


def _test_1_nearest_active_melody_onset() -> str:
    from pianosheet.solo_arrange import nearest_active_melody_onset

    active = {4, 6, 12}
    topline = {4: 72, 6: 69, 12: 74}
    assert nearest_active_melody_onset(4, active, topline, window=1) == (4, 72)
    assert nearest_active_melody_onset(5, active, topline, window=1) == (6, 69), "tie must pick lower pitch"
    assert nearest_active_melody_onset(11, active, topline, window=1) == (12, 74)
    assert nearest_active_melody_onset(10, active, topline, window=1) is None
    return "nearest_active_melody_onset exact/window/tie PASS"


def _test_2_cross_barline_vocal_and_intro_clip() -> str:
    from pianosheet.solo_arrange import build_continuous_melody

    ms = _mk_measures(3, structures={0: "intro", 1: "verse", 2: "verse"})
    # Vocal starts in bar 0 at slot 12 and holds through bar 1 to slot 24; bar 1 has ins_notes
    vocal = [ScoreNote(12, 24, 64, "Vocal", 80), ScoreNote(32, 40, 67, "Vocal", 80)]
    ins = [
        ScoreNote(0, 8, 60, "RH", 75),
        ScoreNote(8, 16, 62, "RH", 75),  # overlaps vocal entry at 12 -> must clip to 12
        ScoreNote(16, 28, 76, "RH", 75), # bar 1 has sustaining vocal -> MUST NOT overwrite
    ]
    bp = _mk_bp("s2", ms, vocal_notes=vocal, ins_notes=ins)
    mel = build_continuous_melody(bp, None, level="standard")
    assert mel.bar_sources[0] == "vocal" or mel.bar_sources[1] == "vocal"
    assert mel.bar_sources[1] == "vocal", mel.bar_sources
    # Bar 1 must NOT contain ins pitch 76
    assert not any(n.midi == 76 for n in mel.notes), mel.notes
    # Ins note before first vocal onset (12) must end <= 12
    assert all(n.slot_off <= 12 for n in mel.notes if n.slot_on < 12), mel.notes
    return "cross-barline vocal sustain & intro tail clip PASS"


def _test_3_vocal_only_median_anchor() -> str:
    from pianosheet.solo_arrange import build_continuous_melody

    ms = _mk_measures(4, structures={0: "intro", 1: "intro", 2: "verse", 3: "verse"})
    vocal = [
        ScoreNote(32, 36, 70, "Vocal", 80),
        ScoreNote(36, 40, 72, "Vocal", 80),
        ScoreNote(40, 44, 71, "Vocal", 80),
        ScoreNote(48, 56, 70, "Vocal", 80),
    ]
    high_intro = [
        ScoreNote(0, 8, 92, "RH", 75),
        ScoreNote(8, 16, 94, "RH", 75),
        ScoreNote(16, 24, 95, "RH", 75),
        ScoreNote(24, 32, 96, "RH", 75),
    ]
    bp_no_intro = _mk_bp("v_only", ms, vocal_notes=vocal)
    bp_with_intro = _mk_bp("v_intro", ms, vocal_notes=vocal, ins_notes=high_intro)
    mel0 = build_continuous_melody(bp_no_intro, None, level="novice")
    mel1 = build_continuous_melody(bp_with_intro, None, level="novice")
    assert [n.midi for n in mel1.notes if n.slot_on >= 32] == [n.midi for n in mel0.notes], (mel0.notes, mel1.notes)
    assert any(n.slot_on < 32 for n in mel1.notes), "intro must be filled"
    assert all(60 <= n.midi <= 79 for n in mel1.notes), mel1.notes
    return "vocal-only median anchor & independent intro clamp PASS"


def _test_4_piano_confidence_and_bleed_guard() -> str:
    from pianosheet.solo_arrange import build_continuous_melody, compute_measure_piano_confidence

    ms = _mk_measures(10, bar_s=1.0)
    sr = 22050
    t = np.arange(sr * 10, dtype=np.float32) / sr
    orig = 0.5 * np.sin(2 * math.pi * 440.0 * t)
    # Sparse real piano: 2 strong intro bars (rms_ratio ~ 0.4), 8 silent bars
    sparse_piano = np.zeros_like(orig)
    sparse_piano[: sr * 2] = 0.2 * np.sin(2 * math.pi * 440.0 * t[: sr * 2])
    ta_sparse = [
        ScoreNote(0, 4, 60, "RH", 70), ScoreNote(4, 8, 64, "RH", 70),
        ScoreNote(16, 20, 62, "RH", 70), ScoreNote(20, 24, 65, "RH", 70),
    ]
    with tempfile.TemporaryDirectory() as td:
        orig_p = _write_wav(Path(td) / "orig.wav", orig, sr)
        sparse_p = _write_wav(Path(td) / "sparse.wav", sparse_piano, sr)
        confs, g_dis = compute_measure_piano_confidence(ms, ta_sparse, sparse_p, orig_p, ta_rms_ratio=0.18, ta_sep_mode="piano")
        assert g_dis is False, f"sparse real piano must NOT be globally disabled: {confs}"
        assert confs[0].confident and confs[1].confident and not confs[5].confident

        # Uniform low bleed: all active bars at rms_ratio=0.09 -> global_disabled=True
        bleed_piano = 0.045 * np.sin(2 * math.pi * 440.0 * t)
        bleed_p = _write_wav(Path(td) / "bleed.wav", bleed_piano, sr)
        ta_all = [ScoreNote(i * 16, i * 16 + 4, 60, "RH", 60) for i in range(10)] + [
            ScoreNote(i * 16 + 4, i * 16 + 8, 64, "RH", 60) for i in range(10)
        ]
        _cb, g_bleed = compute_measure_piano_confidence(ms, ta_all, bleed_p, orig_p, ta_rms_ratio=0.09, ta_sep_mode="piano")
        assert g_bleed is True, "uniform low bleed must disable fusion"

        # Empty vocals + separated bleed -> MUST block Track A and raise PianoSheetError
        bp_empty = _mk_bp("bleed_empty", ms)
        try:
            build_continuous_melody(bp_empty, ta_all, "standard", piano_conf=_cb, global_disabled=True, ta_sep_mode="piano")
            raise AssertionError("Expected PianoSheetError when global_disabled blocks empty-vocal bleed Track A")
        except PianoSheetError:
            pass

        # Pure piano exception: ta_sep_mode == "none" -> global_disabled is False
        _cp, g_pure = compute_measure_piano_confidence(ms, ta_all, bleed_p, orig_p, ta_rms_ratio=0.01, ta_sep_mode="none")
        assert g_pure is False, "pure piano (sep_mode='none') must not trigger global bleed guard"

        # Audio unavailable: bar_rms_ratio is None -> RMS global guard disabled
        confs_no_audio, g_na = compute_measure_piano_confidence(ms, ta_sparse, None, None, ta_rms_ratio=None, ta_sep_mode="piano")
        assert g_na is False and confs_no_audio[0].bar_rms_ratio is None and confs_no_audio[0].confident
    return "piano confidence, sparse guard, bleed block, pure-piano & no-audio PASS"


def _test_5_low_end_groove_rfft() -> str:
    from pianosheet.solo_arrange import extract_low_end_groove

    ms = _mk_measures(2, bar_s=2.0)
    sr = 22050
    total = sr * 4
    sig = np.zeros(total, dtype=np.float32)
    # Place 80 Hz bursts at t=0.0s (slot 0), t=1.0s (slot 8), t=2.0s (slot 16)
    for t0 in (0.0, 1.0, 2.0):
        i0 = int(t0 * sr)
        n = int(0.12 * sr)
        env = np.hanning(n).astype(np.float32)
        tt = np.arange(n, dtype=np.float32) / sr
        sig[i0 : i0 + n] += 0.9 * env * np.sin(2 * math.pi * 80.0 * tt)
    with tempfile.TemporaryDirectory() as td:
        wav = _write_wav(Path(td) / "band.wav", sig, sr)
        groove = extract_low_end_groove(ms, wav, None)
        assert groove.signal_source == "band_stem_lowpass_180hz", groove
        assert any(abs(s - 8) <= 1 for s in groove.peak_slots), groove.peak_slots
        assert any(abs(s - 16) <= 1 for s in groove.peak_slots), groove.peak_slots
        for m_idx, rels in groove.bar_rel_peak_slots.items():
            assert all(0 <= r < 16 for r in rels), (m_idx, rels)

    empty_g = extract_low_end_groove(ms, None, None)
    assert empty_g.signal_source == "unavailable" and len(empty_g.peak_slots) == 0
    return "low_end_groove rfft <180Hz & coordinate separation PASS"


def _test_6_coalesce_repeated_melody_notes() -> str:
    from pianosheet.solo_arrange import coalesce_repeated_melody_notes

    ms = _mk_measures(2)
    # Bar 0: rel 0..2, rel 2..3, rel 3..4 (odd 16th repeat -> merges into rel 2!)
    # Bar 0->1 boundary: rel 14..16 and slot 16..18 (cross-barline -> MUST NOT merge)
    # Bar 1: rel 0..2, rel 2..4, rel 4..6 (strong beat rel 4 -> MUST NOT merge)
    mel = [
        ScoreNote(0, 2, 64, "RH", 80, voice=1),
        ScoreNote(2, 3, 64, "RH", 80, voice=1),
        ScoreNote(3, 4, 64, "RH", 80, voice=1),
        ScoreNote(14, 16, 67, "RH", 80, voice=1),
        ScoreNote(16, 18, 67, "RH", 80, voice=1),
        ScoreNote(20, 22, 69, "RH", 80, voice=1),
    ]
    out, count, cmap = coalesce_repeated_melody_notes(mel, ms)
    assert count == 1, (count, cmap, out)
    assert cmap == {3: 2}, cmap
    assert any(n.slot_on == 2 and n.slot_off == 4 and n.midi == 64 for n in out), out
    assert any(n.slot_on == 16 and n.slot_off == 18 and n.midi == 67 for n in out), out
    return "coalesce_repeated_melody_notes weak-subdivision & map PASS"


def _test_7_scheme_beta_fusion_and_b9_clash() -> str:
    from pianosheet.solo_arrange import arrange_solo_piano

    ms = _mk_measures(2, structures={0: "verse", 1: "verse"})
    chords = [_mk_chord(0, 0, "C:maj"), _mk_chord(16, 1, "C:maj")]
    # Melody holds 72 (C5) [0, 8), rests/sustains, then next onset 72 (C5) at slot 12
    vocal = [ScoreNote(0, 8, 72, "Vocal", 80), ScoreNote(12, 20, 72, "Vocal", 80)]
    # Track A has:
    # - at slot 0: M7 (61, 11 st below 72 -> ALLOWED!) and b9 (59 -> 13 st below 72 -> REJECTED/REPLACED!)
    # - at slot 0: high note 76 (E5 > 72 -> folded down octave to 64!)
    # - at slot 5 (breathing dialogue window): high fill-in 79 [5, 16) that lingers past slot 12 -> MUST truncate to <= 12
    ta = [
        ScoreNote(0, 4, 48, "LH", 70),
        ScoreNote(0, 4, 61, "RH", 70),  # 11 st below 72 -> major 7th, allowed
        ScoreNote(0, 4, 59, "RH", 70),  # 13 st below 72 -> compound b9 clash!
        ScoreNote(0, 4, 76, "RH", 70),  # > 72 -> octave shift down to 64
        ScoreNote(5, 16, 79, "RH", 75), # high fill-in lingering across slot 12
        ScoreNote(12, 16, 48, "LH", 70),
        ScoreNote(16, 20, 48, "LH", 70),
        ScoreNote(16, 20, 64, "RH", 70),
    ]
    bp = _mk_bp("beta_test", ms, vocal_notes=vocal, chords=chords)
    res = arrange_solo_piano(bp, ta, level="concert", ta_sep_mode="piano")
    assert res.solo_source == "hybrid_fusion", res.solo_source
    assert res.hybrid_fused_bars >= 1, res.hybrid_fused_bars
    # At slot 0: top must be 72, b9 (59) must NOT be present alongside 72
    rh_0 = [n.midi for n in res.notes if n.staff == "RH" and n.slot_on == 0]
    assert max(rh_0) == 72, rh_0
    assert 59 not in rh_0, f"compound b9 (59) must be rejected below 72: {rh_0}"
    # High fill-in starting at slot 5 must NOT sound at slot 12
    rh_at_12 = [n for n in res.notes if n.staff == "RH" and n.slot_on <= 12 < n.slot_off]
    assert max(n.midi for n in rh_at_12) == 72, rh_at_12
    assert all(n.pedal_slot_off is None for n in res.notes)
    return "Scheme B fusion, b9 vs M7 clash & fill-in truncation PASS"


def _test_8_stage4_textures_meters_and_chorus_octave() -> str:
    from pianosheet.arrange import check_playability
    from pianosheet.solo_arrange import PROFILE_BROKEN_LH_SPAN, arrange_solo_piano

    # 4/4 Verse + Chorus for concert: LH broken arp non-overlapping, Chorus RH octave down
    ms = _mk_measures(2, structures={0: "verse", 1: "chorus"})
    chords = [_mk_chord(0, 0, "C:maj"), _mk_chord(16, 1, "F:maj")]
    vocal = [
        ScoreNote(0, 8, 64, "Vocal", 80), ScoreNote(8, 16, 67, "Vocal", 80),
        ScoreNote(16, 24, 72, "Vocal", 85), ScoreNote(24, 32, 74, "Vocal", 85),
    ]
    bp = _mk_bp("tex44", ms, vocal_notes=vocal, chords=chords)
    res_std = arrange_solo_piano(bp, None, level="standard")
    res_con = arrange_solo_piano(bp, None, level="concert")
    assert check_playability(res_std.notes, max_rh_notes=3, max_rh_span=10, max_lh_notes=2, max_lh_span=12) == []
    assert check_playability(res_con.notes, max_rh_notes=4, max_rh_span=12, max_lh_notes=3, max_lh_span=12) == []
    # Broken LH arp notes must be strictly non-overlapping and <= 16 semitones span in bar 0
    arp_0 = sorted([n for n in res_std.notes if n.staff == "LH" and n.reason == "solo_lh_arp" and n.slot_on < 16], key=lambda n: n.slot_on)
    assert arp_0, "expected solo_lh_arp notes in verse"
    for i in range(len(arp_0) - 1):
        assert arp_0[i].slot_off <= arp_0[i + 1].slot_on, "arp must be strictly non-overlapping"
    assert max(n.midi for n in arp_0) - min(n.midi for n in arp_0) <= PROFILE_BROKEN_LH_SPAN["solo_standard"]
    # Chorus concert RH at slot 16 has downward octave thickening [60, 72]
    rh_ch = sorted(n.midi for n in res_con.notes if n.staff == "RH" and n.slot_on == 16)
    assert rh_ch[-1] == 72 and 60 in rh_ch, rh_ch

    # Multi-meter sanity: 3/4, 6/8, 12/8, 2/4
    for m_num, m_den, b_slots in ((3, 4, 12), (6, 8, 12), (12, 8, 24), (2, 4, 8)):
        mms = _mk_measures(2, bar_slots=b_slots, m_num=m_num, m_den=m_den, structures={0: "verse", 1: "chorus"})
        mbp = _mk_bp(f"m{m_num}_{m_den}", mms, vocal_notes=[ScoreNote(0, 4, 67, "Vocal", 80), ScoreNote(b_slots, b_slots + 4, 69, "Vocal", 80)], chords=[_mk_chord(0, 0, "G:maj"), _mk_chord(b_slots, 1, "C:maj")])
        r = arrange_solo_piano(mbp, None, level="concert")
        assert check_playability(r.notes, max_rh_notes=4, max_rh_span=12, max_lh_notes=3, max_lh_span=12) == [], f"{m_num}/{m_den}"
    return "Stage 4 non-overlapping 1-5-10, Chorus downward octave & 5 meters PASS"


def _test_9_sanitizer_and_music21_two_voice_roundtrip() -> str:
    from pianosheet.engrave import build_piano_solo_score, export_musicxml_and_midi, verify_roundtrip
    from pianosheet.solo_arrange import sanitize_solo_notes

    ms = _mk_measures(2)
    # Cross-barline RH Voice 1 melody [12, 20) + Voice 2 trying to cross barline [8, 20) + lingering high fill [4, 20)
    raw = [
        ScoreNote(12, 20, 67, "RH", 80, voice=1),
        ScoreNote(8, 20, 60, "RH", 65, voice=2),
        ScoreNote(4, 20, 79, "RH", 70, voice=2, pedal_slot_off=24),
        ScoreNote(0, 16, 48, "LH", 70, voice=1),
        ScoreNote(16, 32, 48, "LH", 70, voice=1),
    ]
    clean = sanitize_solo_notes(
        raw, ms, active_melody_onsets={12}, target_topline={12: 67},
        key_tonic="C", key_mode="major",
        max_rh_notes=3, max_rh_span=10, max_lh_notes=2, max_lh_span=12,
    )
    assert all(n.pedal_slot_off is None for n in clean)
    # High lingering fill 79 must NOT sound at slot 12
    assert not any(n.midi == 79 and n.slot_on <= 12 < n.slot_off for n in clean), clean
    # Voice 2 must NOT cross barline (slot 16)
    assert all(n.slot_off <= 16 for n in clean if n.voice == 2 and n.slot_on < 16), clean
    bp = _mk_bp("rt2v", ms)
    score, logical = build_piano_solo_score(bp, clean)
    with tempfile.TemporaryDirectory() as td:
        xp = Path(td) / "rt.musicxml"
        mp = Path(td) / "rt.mid"
        export_musicxml_and_midi(score, xp, mp)
        rt = verify_roundtrip(xp, mp, logical, bpm=120.0)
        assert rt["ok"] is True, rt
    # Verify solo_arrange.py stays < 800 lines
    n_lines = len((Path(__file__).parent / "solo_arrange.py").read_text(encoding="utf-8").splitlines())
    assert n_lines < 800, f"solo_arrange.py has {n_lines} lines (>= 800)"
    return f"sanitizer, 2-voice cross-barline round-trip & <800 lines ({n_lines}) PASS"


def _test_10_solo_metrics_hard_gates_and_formulas() -> str:
    from pianosheet.solo_metrics import compute_solo_metrics, format_solo_metrics_markdown, solo_hard_gates_ok

    ms = _mk_measures(1, structures={0: "verse"})
    chords = [_mk_chord(0, 0, "C:maj")]
    bp = _mk_bp("met1", ms, chords=chords)
    limits = {"max_rh_notes": 3, "max_rh_span": 10, "max_lh_notes": 2, "max_lh_span": 12}

    # 1. Empty sounding guard: must count 1 violation and NOT raise ValueError
    m_empty = compute_solo_metrics(
        bp, [], "solo_standard", limits, roundtrip_ok=True,
        active_melody_onsets={0}, effective_vocal_onsets={0}, raw_vocal_onsets={0},
        target_topline={0: 67}, bar_sources={0: "vocal"},
    )
    assert m_empty["topline_invariant_violations"] == 1, m_empty
    ok, reasons = solo_hard_gates_ok(m_empty)
    assert not ok and "topline_invariant_violations" in reasons[0]

    # 2. roundtrip_ok=False triggers failure
    m_rt = compute_solo_metrics(
        bp, [ScoreNote(0, 4, 67, "RH", 80, voice=1)], "solo_standard", limits, roundtrip_ok=False,
        active_melody_onsets={0}, effective_vocal_onsets={0}, raw_vocal_onsets={0},
        target_topline={0: 67}, bar_sources={0: "vocal"},
    )
    ok_rt, reasons_rt = solo_hard_gates_ok(m_rt)
    assert not ok_rt and "roundtrip_failed" in reasons_rt

    # 3. broken_lh_span_violations scoped ONLY to reason=="solo_lh_arp"
    notes_arp_bad = [
        ScoreNote(0, 2, 36, "LH", 70, reason="solo_lh_arp", voice=1),
        ScoreNote(2, 4, 53, "LH", 70, reason="solo_lh_arp", voice=1), # span 17 > 16!
    ]
    m_arp = compute_solo_metrics(
        bp, notes_arp_bad, "solo_standard", limits, roundtrip_ok=True,
        active_melody_onsets=set(), effective_vocal_onsets=set(), raw_vocal_onsets=set(),
        target_topline={}, bar_sources={0: "empty"},
    )
    assert m_arp["broken_lh_span_violations"] == 1, m_arp

    notes_fused_wide = [
        ScoreNote(0, 2, 36, "LH", 70, reason="fused_lh", voice=1),
        ScoreNote(2, 4, 55, "LH", 70, reason="fused_lh", voice=1), # span 19, NOT solo_lh_arp
    ]
    m_fw = compute_solo_metrics(
        bp, notes_fused_wide, "solo_standard", limits, roundtrip_ok=True,
        active_melody_onsets=set(), effective_vocal_onsets=set(), raw_vocal_onsets=set(),
        target_topline={}, bar_sources={0: "empty"},
    )
    assert m_fw["broken_lh_span_violations"] == 0, m_fw

    # 4. True Recall denominator: 8/10 matched even with 10 extra notes -> 0.8
    eff_v = {i * 2 for i in range(10)}
    tl = {s: 60 for s in eff_v}
    rh_notes = [ScoreNote(s, s + 2, 60, "RH", 80, voice=1) for s in sorted(eff_v)[:8]]
    # Add extra notes far from the missing 2 onsets
    ms2 = _mk_measures(4)
    bp2 = _mk_bp("rec", ms2, chords=[_mk_chord(0, 0, "C:maj")])
    for k in range(10):
        s_extra = 30 + k * 2
        rh_notes.append(ScoreNote(s_extra, s_extra + 2, 72, "RH", 70, voice=1))
    m_rec = compute_solo_metrics(
        bp2, rh_notes, "solo_standard", limits, roundtrip_ok=True,
        active_melody_onsets=eff_v, effective_vocal_onsets=eff_v, raw_vocal_onsets=eff_v,
        target_topline=tl, bar_sources={0: "vocal", 1: "vocal"},
    )
    assert abs(m_rec["vocal_onset_recall"] - 0.8) < 1e-6, m_rec["vocal_onset_recall"]

    # 5. Exact isolated_16th_rest_ratio: [0,4), [5,8), [10,16) in bar [0,16) -> 1 isolated / (3+2) = 0.2
    rest_notes = [
        ScoreNote(0, 4, 60, "RH", 80, voice=1),
        ScoreNote(5, 8, 62, "RH", 80, voice=1),
        ScoreNote(10, 16, 64, "RH", 80, voice=1),
    ]
    m_rest = compute_solo_metrics(
        bp, rest_notes, "solo_standard", limits, roundtrip_ok=True,
        active_melody_onsets={0, 5, 10}, effective_vocal_onsets={0, 5, 10}, raw_vocal_onsets={0, 5, 10},
        target_topline={0: 60, 5: 62, 10: 64}, bar_sources={0: "vocal"},
    )
    assert abs(m_rest["isolated_16th_rest_ratio"] - 0.2) < 1e-6, m_rest["isolated_16th_rest_ratio"]
    md = format_solo_metrics_markdown(m_rest)
    assert md and any("isolated_16th_rest_ratio" in line for line in md)
    return "solo_metrics Hard Gates, empty guard, arp scope, recall & rest ratio PASS"


def _write_fake_ss2(ss2_dir: Path, vocal_on_bar1: bool = True) -> None:
    import json

    ss2_dir.mkdir(parents=True, exist_ok=True)
    measures = [
        {"index": 0, "start": 0.0, "end": 2.0, "score_start": 0.0, "score_end": 1.0, "leading_rest": 0.0, "trailing_rest": 0.0},
        {"index": 1, "start": 2.0, "end": 4.0, "score_start": 1.0, "score_end": 2.0, "leading_rest": 0.0, "trailing_rest": 0.0},
        {"index": 2, "start": 4.0, "end": 6.0, "score_start": 2.0, "score_end": 3.0, "leading_rest": 0.0, "trailing_rest": 0.0},
    ]
    events_list = [
        {"subbeat": 0, "time": 0.0, "values": {"rhythm": {"meter": [4, 4], "eighth_position": 0}, "structure": "intro", "key": "C:major", "chord": "C:maj", "melody": [{"track": 1, "pitch": 64, "end_time": 0.5}]}},
        {"subbeat": 4, "time": 0.5, "values": {"rhythm": {"eighth_position": 2}, "melody": [{"track": 1, "pitch": 67, "end_time": 1.0}]}},
        {"subbeat": 0, "time": 2.0, "values": {"rhythm": {"eighth_position": 0}, "structure": "verse", "chord": "F:maj", "melody": ([{"track": 0, "pitch": 69, "end_time": 3.0}] if vocal_on_bar1 else [])}},
        {"subbeat": 0, "time": 4.0, "values": {"rhythm": {"eighth_position": 0}, "structure": "chorus", "chord": "G:maj", "melody": ([{"track": 0, "pitch": 72, "end_time": 5.0}] if vocal_on_bar1 else [])}},
    ]
    tracks = [
        {
            "name": "Instrumental",
            "program": 0,
            "notes": [
                {"pitch": 64, "start": 0.0, "end": 0.5, "velocity": 80},
                {"pitch": 67, "start": 0.5, "end": 1.0, "velocity": 80},
            ],
        },
        {
            "name": "Vocal",
            "program": 0,
            "notes": (
                [
                    {"pitch": 69, "start": 2.0, "end": 3.0, "velocity": 85},
                    {"pitch": 72, "start": 4.0, "end": 5.0, "velocity": 90},
                ]
                if vocal_on_bar1
                else []
            ),
        },
    ]
    pb = {"version": 1, "duration": 6.0, "measures": measures, "tracks": tracks, "warnings": []}
    ev = {"schema_version": 1, "events": events_list, "has_eos": True}
    (ss2_dir / "playback.json").write_text(json.dumps(pb), encoding="utf-8")
    (ss2_dir / "events.json").write_text(json.dumps(ev), encoding="utf-8")


def _test_11_simplify_versioning_and_dual_track_pipeline() -> str:
    import json
    from unittest import mock

    from pianosheet.simplify import (
        ACCOMP_ALGO_VERSION,
        SOLO_ALGO_VERSION,
        generate_variant,
        is_variant_cache_valid,
    )

    assert SOLO_ALGO_VERSION == 3
    assert ACCOMP_ALGO_VERSION == 2
    assert is_variant_cache_valid("solo_novice", None) is False
    assert is_variant_cache_valid("solo_novice", {"profile": "solo_novice"}) is False
    assert is_variant_cache_valid("solo_novice", {"algo_version": 2}) is False
    assert is_variant_cache_valid("solo_novice", {"algo_version": SOLO_ALGO_VERSION}) is True
    assert is_variant_cache_valid("accomp_novice", {"profile": "accomp_novice"}) is False
    assert is_variant_cache_valid("accomp_novice", {"algo_version": ACCOMP_ALGO_VERSION}) is True

    with tempfile.TemporaryDirectory() as td:
        r_root = Path(td) / "results"
        sid = "cache_repro"
        ss2_dir = r_root / "v2-track-b" / sid / "ss2"
        _write_fake_ss2(ss2_dir, vocal_on_bar1=True)

        # Seed legacy v1 cache WITHOUT algo_version
        vdir = r_root / "v2-variants" / sid / "solo_novice__original__f1"
        vdir.mkdir(parents=True, exist_ok=True)
        (vdir / "report.json").write_text(json.dumps({"song_id": sid, "profile": "solo_novice"}), encoding="utf-8")
        (vdir / "sync_map.json").write_text("{}", encoding="utf-8")
        (vdir / f"{sid}.piano.musicxml").write_text("<score-partwise/>", encoding="utf-8")
        (vdir / f"{sid}.piano.mid").write_bytes(b"MThd")

        # force=False MUST invalidate legacy cache and regenerate with current SOLO_ALGO_VERSION
        rep_n = generate_variant(sid, "solo_novice", "original", True, results_root=r_root, no_pdf=True, no_wav=True, force=False)
        assert rep_n.get("cached") is False, rep_n
        assert rep_n.get("algo_version") == SOLO_ALGO_VERSION, rep_n
        assert rep_n["solo_metrics"]["intro_interlude_coverage"] == 1.0, rep_n["solo_metrics"]

        # solo_standard generation + persisted lyric metadata
        rep_s = generate_variant(sid, "solo_standard", "original", True, results_root=r_root, no_pdf=True, no_wav=True, force=True)
        assert rep_s.get("algo_version") == SOLO_ALGO_VERSION
        assert rep_s.get("vocal_bars") == [1, 2], rep_s
        assert isinstance(rep_s.get("lyric_anchor_slots"), list) and len(rep_s["lyric_anchor_slots"]) >= 2
        assert isinstance(rep_s.get("lyric_coalesce_map"), dict)
        assert rep_s["solo_metrics"]["playability_violations"] == 0
        assert rep_s["solo_metrics"]["topline_invariant_violations"] == 0
        assert rep_s["solo_metrics"]["roundtrip_ok"] is True

        # Fail-Closed: force stale cache + double Hard Gate failure -> staging & stale var_dir purged
        stale_dir = r_root / "v2-variants" / sid / "solo_concert__original__f1"
        stale_dir.mkdir(parents=True, exist_ok=True)
        (stale_dir / "report.json").write_text(json.dumps({"song_id": sid, "profile": "solo_concert"}), encoding="utf-8")
        with mock.patch("pianosheet.solo_metrics.solo_hard_gates_ok", return_value=(False, ["mock_fail"])):
            try:
                generate_variant(sid, "solo_concert", "original", True, results_root=r_root, no_pdf=True, no_wav=True, force=False)
                raise AssertionError("Expected PianoSheetError on Fail-Closed")
            except PianoSheetError:
                pass
        assert not stale_dir.exists(), "stale invalid var_dir must be purged on Fail-Closed"
        staging_left = list((r_root / "v2-variants" / sid).glob("*.staging.*"))
        assert staging_left == [], staging_left

    return "simplify versioning, cache invalidation, lyric metadata & Fail-Closed PASS"


def _test_12_review_fixes_cluster_off_and_lh_span() -> str:
    from pianosheet.arrange import check_playability
    from pianosheet.engrave import build_piano_solo_score, export_musicxml_and_midi, verify_roundtrip
    from pianosheet.solo_arrange import sanitize_solo_notes

    ms = _mk_measures(2)
    # 1. Unequal slot_off in same (staff, voice, slot_on) MUST be unified so music21 roundtrip passes with 0 unclosed ties
    raw = [
        ScoreNote(0, 4, 48, "LH", 70, voice=1),
        ScoreNote(0, 1, 55, "LH", 70, voice=1),  # unequal slot_off!
        ScoreNote(12, 20, 67, "RH", 80, voice=1),
        ScoreNote(12, 16, 60, "RH", 65, voice=1),  # unequal slot_off crossing barline!
    ]
    clean = sanitize_solo_notes(
        raw, ms, active_melody_onsets={12}, target_topline={12: 67},
        key_tonic="C", key_mode="major",
        max_rh_notes=3, max_rh_span=10, max_lh_notes=2, max_lh_span=12,
    )
    by_k: dict[tuple[str, int, int], set[int]] = {}
    for n in clean:
        by_k.setdefault((n.staff, n.voice, n.slot_on), set()).add(n.slot_off)
    assert all(len(v) == 1 for v in by_k.values()), f"unequal slot_off remained: {by_k}"
    assert check_playability(clean, max_rh_notes=3, max_rh_span=10, max_lh_notes=2, max_lh_span=12) == []

    bp = _mk_bp("unify_rt", ms)
    sc, lg = build_piano_solo_score(bp, clean)
    with tempfile.TemporaryDirectory() as td:
        xp = Path(td) / "u.musicxml"
        mp = Path(td) / "u.mid"
        export_musicxml_and_midi(sc, xp, mp)
        rt = verify_roundtrip(xp, mp, lg, 120.0)
        assert rt["ok"] is True, rt

    # 2. Cross-hand octave drop MUST NOT leave simultaneous LH span > 12
    raw_xh = [
        ScoreNote(0, 2, 54, "LH", 70, voice=1),
        ScoreNote(0, 4, 52, "LH", 70, voice=1),
        ScoreNote(2, 4, 51, "RH", 80, voice=1),
    ]
    clean_xh = sanitize_solo_notes(
        raw_xh, ms, active_melody_onsets={2}, target_topline={2: 51},
        key_tonic="C", key_mode="major",
        max_rh_notes=3, max_rh_span=10, max_lh_notes=2, max_lh_span=12,
    )
    assert check_playability(clean_xh, max_rh_notes=3, max_rh_span=10, max_lh_notes=2, max_lh_span=12) == [], clean_xh
    return "cluster slot_off unification & post-cross-hand LH span re-prune PASS"


def _test_13_cross_voice_same_pitch_midi_roundtrip() -> str:
    from pianosheet.engrave import build_piano_solo_score, export_musicxml_and_midi, verify_roundtrip
    from pianosheet.solo_arrange import sanitize_solo_notes

    ms = _mk_measures(2)
    raw = [
        # Case 1: v2 starts before v1 on same pitch (69) and overlaps
        ScoreNote(11, 13, 69, "RH", 65, voice=2),
        ScoreNote(12, 13, 69, "RH", 85, voice=1),
        # Case 2: v1 holds (64) across [16, 30) while v2 starts on same pitch (64) + chordmate (60)
        ScoreNote(16, 30, 64, "RH", 85, voice=1),
        ScoreNote(20, 24, 64, "RH", 65, voice=2),
        ScoreNote(20, 24, 60, "RH", 65, voice=2),
        ScoreNote(0, 16, 48, "LH", 70, voice=1),
        ScoreNote(16, 32, 48, "LH", 70, voice=1),
    ]
    clean = sanitize_solo_notes(
        raw, ms, active_melody_onsets={12, 16}, target_topline={12: 69, 16: 64},
        key_tonic="C", key_mode="major",
        max_rh_notes=4, max_rh_span=12, max_lh_notes=2, max_lh_span=12,
    )
    # Zero same-staff same-pitch overlaps across voices
    for staff in ("RH", "LH"):
        st = [n for n in clean if n.staff == staff]
        for i in range(len(st)):
            for j in range(i + 1, len(st)):
                a, b = st[i], st[j]
                assert not (a.midi == b.midi and a.slot_on < b.slot_off and b.slot_on < a.slot_off), (a, b)
    # Uniform slot_off per (staff, voice, slot_on)
    by_k: dict[tuple[str, int, int], set[int]] = {}
    for n in clean:
        by_k.setdefault((n.staff, n.voice, n.slot_on), set()).add(n.slot_off)
    assert all(len(v) == 1 for v in by_k.values()), by_k

    bp = _mk_bp("cv_same_pitch", ms)
    sc, lg = build_piano_solo_score(bp, clean)
    with tempfile.TemporaryDirectory() as td:
        xp = Path(td) / "cv.musicxml"
        mp = Path(td) / "cv.mid"
        export_musicxml_and_midi(sc, xp, mp)
        rt = verify_roundtrip(xp, mp, lg, 120.0)
        assert rt["ok"] is True and rt["midi"]["dur_ok"] is True, rt
    return "cross-voice same-pitch overlap eliminated & MIDI dur_ok=True PASS"


TESTS = [
    ("1 nearest_active_melody_onset", _test_1_nearest_active_melody_onset),
    ("2 cross-barline vocal & intro clip", _test_2_cross_barline_vocal_and_intro_clip),
    ("3 vocal-only median anchor", _test_3_vocal_only_median_anchor),
    ("4 piano confidence & bleed guard", _test_4_piano_confidence_and_bleed_guard),
    ("5 low-end groove rfft <180Hz", _test_5_low_end_groove_rfft),
    ("6 coalesce repeated melody notes", _test_6_coalesce_repeated_melody_notes),
    ("7 Scheme B fusion & b9 clash", _test_7_scheme_beta_fusion_and_b9_clash),
    ("8 Stage 4 textures, meters & octave", _test_8_stage4_textures_meters_and_chorus_octave),
    ("9 sanitizer & 2-voice round-trip", _test_9_sanitizer_and_music21_two_voice_roundtrip),
    ("10 solo_metrics Hard Gates & formulas", _test_10_solo_metrics_hard_gates_and_formulas),
    ("11 simplify versioning & Fail-Closed", _test_11_simplify_versioning_and_dual_track_pipeline),
    ("12 cluster slot_off & LH span fix", _test_12_review_fixes_cluster_off_and_lh_span),
    ("13 cross-voice same-pitch MIDI round-trip", _test_13_cross_voice_same_pitch_midi_roundtrip),
]


def run_self_test() -> int:
    passed = 0
    for name, fn in TESTS:
        try:
            msg = fn()
            print(f"[PASS] {name}: {msg}")
            passed += 1
        except Exception as exc:
            print(f"[FAIL] {name}: {type(exc).__name__}: {exc}")
    print(f"\nselftest_solo: {passed}/{len(TESTS)} passed")
    return 0 if passed == len(TESTS) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(run_self_test())
