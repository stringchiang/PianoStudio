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


TESTS = [
    ("1 nearest_active_melody_onset", _test_1_nearest_active_melody_onset),
    ("2 cross-barline vocal & intro clip", _test_2_cross_barline_vocal_and_intro_clip),
    ("3 vocal-only median anchor", _test_3_vocal_only_median_anchor),
    ("4 piano confidence & bleed guard", _test_4_piano_confidence_and_bleed_guard),
    ("5 low-end groove rfft <180Hz", _test_5_low_end_groove_rfft),
    ("6 coalesce repeated melody notes", _test_6_coalesce_repeated_melody_notes),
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
