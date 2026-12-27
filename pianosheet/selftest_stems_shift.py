"""Self-tests for ffmpeg librubberband white-key stem shifting (sync, length, pitch, cache, pruning)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

import numpy as np
import soundfile as sf


def _make_pulse_track(sr: int, duration_s: float, freq_hz: float, pulse_times: tuple[float, ...]) -> np.ndarray:
    n = int(round(duration_s * sr))
    t = np.arange(n, dtype=np.float64) / sr
    out = np.zeros(n, dtype=np.float32)
    burst_len = int(round(0.45 * sr))
    attack_len = int(round(0.015 * sr))
    decay_len = int(round(0.08 * sr))
    env = np.ones(burst_len, dtype=np.float64)
    env[:attack_len] = np.linspace(0.0, 1.0, attack_len)
    env[-decay_len:] = np.linspace(1.0, 0.0, decay_len)
    for pt in pulse_times:
        i0 = int(round(pt * sr))
        i1 = min(n, i0 + burst_len)
        seg_len = i1 - i0
        if seg_len <= 0:
            continue
        seg_t = t[i0:i1] - pt
        sig = 0.55 * np.sin(2.0 * np.pi * freq_hz * seg_t) * env[:seg_len]
        out[i0:i1] += sig.astype(np.float32)
    return np.stack([out, out], axis=1)


def _envelope_lag_ms(sig_a: np.ndarray, sig_b: np.ndarray, sr: int, hop_ms: float = 5.0) -> float:
    hop = max(1, int(round((hop_ms / 1000.0) * sr)))
    n = min(len(sig_a), len(sig_b))
    a = sig_a[:n]
    b = sig_b[:n]
    frames = n // hop
    ea = np.sqrt(np.mean(a[: frames * hop].reshape(frames, hop) ** 2, axis=1))
    eb = np.sqrt(np.mean(b[: frames * hop].reshape(frames, hop) ** 2, axis=1))
    ea = ea - np.mean(ea)
    eb = eb - np.mean(eb)
    corr = np.correlate(ea, eb, mode="full")
    best = int(np.argmax(corr)) - (frames - 1)
    return float(best) * hop_ms


def _dominant_freq_hz(mono: np.ndarray, sr: int, start_s: float, end_s: float) -> float:
    i0 = int(round(start_s * sr))
    i1 = int(round(end_s * sr))
    seg = mono[i0:i1].astype(np.float64)
    win = np.hanning(len(seg))
    spec = np.abs(np.fft.rfft(seg * win, n=1 << 16))
    freqs = np.fft.rfftfreq(1 << 16, d=1.0 / sr)
    mask = (freqs >= 80.0) & (freqs <= 2000.0)
    idx = int(np.argmax(spec[mask]))
    return float(freqs[mask][idx])


class StemsShiftTests(unittest.TestCase):
    def test_shift_tag_validation_and_roundtrip(self) -> None:
        from pianosheet.common import PianoSheetError
        from pianosheet.piano_sep import parse_shift_tag, shift_tag

        for s in (-6, -3, -1, 1, 2, 6):
            tag = shift_tag(s)
            self.assertEqual(parse_shift_tag(tag), s)
        self.assertEqual(shift_tag(-3), "shift_m3")
        self.assertEqual(shift_tag(2), "shift_p2")

        for bad in (0, 7, -7, True, False, "3", None):
            with self.assertRaises(PianoSheetError):
                shift_tag(bad)  # type: ignore[arg-type]

        for bad_tag in ("", "shift_0", "shift_p0", "shift_m7", "shift_p9", "../shift_m1", "shift_x2"):
            self.assertIsNone(parse_shift_tag(bad_tag))

    def test_build_shifted_stems_length_sync_pitch_and_cache(self) -> None:
        from pianosheet.piano_sep import _encode_wav_array_to_mp3, build_shifted_stems

        sr = 44100
        dur_s = 3.5
        pulses = (0.50, 1.50, 2.50)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            song_id = "synth_shift_song"
            stems_dir = root / "v2-track-a" / song_id / "stems"
            stems_dir.mkdir(parents=True, exist_ok=True)

            voc_arr = _make_pulse_track(sr, dur_s, 440.0, pulses)
            pno_arr = _make_pulse_track(sr, dur_s, 523.25, pulses)
            bnd_arr = _make_pulse_track(sr, dur_s, 329.63, pulses)

            _encode_wav_array_to_mp3(voc_arr, sr, stems_dir / "vocals.mp3")
            _encode_wav_array_to_mp3(pno_arr, sr, stems_dir / "piano.mp3")
            _encode_wav_array_to_mp3(bnd_arr, sr, stems_dir / "band.mp3")
            (stems_dir / "stems.json").write_text(
                json.dumps({"mode": "piano", "duration_s": dur_s, "has_band": True}),
                encoding="utf-8",
            )

            res = build_shifted_stems(song_id, -3, root, audio_bitrate="160k")
            self.assertFalse(res["cached"])
            self.assertEqual(res["semitones"], -3)
            self.assertEqual(res["shift_tag"], "shift_m3")
            self.assertTrue(res["has_band"])
            self.assertLessEqual(res["max_raw_len_diff_ms"], 50.0)

            out_dir = stems_dir / "shift_m3"
            self.assertTrue((out_dir / "meta.json").is_file())
            voc_s, sr_v = sf.read(str(out_dir / "vocals.mp3"), dtype="float32", always_2d=True)
            pno_s, sr_p = sf.read(str(out_dir / "piano.mp3"), dtype="float32", always_2d=True)
            bnd_s, sr_b = sf.read(str(out_dir / "band.mp3"), dtype="float32", always_2d=True)
            self.assertEqual((sr_v, sr_p, sr_b), (sr, sr, sr))

            # 1. Equal length check (<= 25 ms diff across stems; <= 50 ms vs original)
            durs_ms = [len(x) / sr * 1000.0 for x in (voc_s, pno_s, bnd_s)]
            self.assertLessEqual(max(durs_ms) - min(durs_ms), 25.0, f"Stem durations diverged: {durs_ms}")
            for d_ms in durs_ms:
                self.assertLessEqual(abs(d_ms - dur_s * 1000.0), 50.0, f"Duration drift vs original: {d_ms}")

            # 2. Cross-stem onset sync check via RMS envelope cross-correlation (<= 15 ms)
            lag_vp = abs(_envelope_lag_ms(voc_s.mean(axis=1), pno_s.mean(axis=1), sr))
            lag_vb = abs(_envelope_lag_ms(voc_s.mean(axis=1), bnd_s.mean(axis=1), sr))
            self.assertLessEqual(lag_vp, 15.0, f"Vocals vs Piano onset lag too high: {lag_vp:.1f} ms")
            self.assertLessEqual(lag_vb, 15.0, f"Vocals vs Band onset lag too high: {lag_vb:.1f} ms")

            # 3. Pitch shift accuracy on piano burst (523.25 * 2**(-3/12) ≈ 440.00 Hz, within ±1.5%)
            expected_hz = 523.25 * (2.0 ** (-3.0 / 12.0))
            got_hz = _dominant_freq_hz(pno_s.mean(axis=1), sr, 0.55, 0.85)
            rel_err = abs(got_hz - expected_hz) / expected_hz
            self.assertLessEqual(
                rel_err,
                0.015,
                f"Expected piano pitch ~{expected_hz:.2f} Hz, got {got_hz:.2f} Hz ({rel_err * 100:.2f}%)",
            )

            # 4. Cache hit
            res2 = build_shifted_stems(song_id, -3, root, audio_bitrate="160k")
            self.assertTrue(res2["cached"])

            # 5. Source mtime/size staleness invalidation
            src_voc = stems_dir / "vocals.mp3"
            st = src_voc.stat()
            os.utime(src_voc, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
            res3 = build_shifted_stems(song_id, -3, root, audio_bitrate="160k")
            self.assertFalse(res3["cached"])

            print(
                f"  [METRICS] max_raw_len_diff_ms={res['max_raw_len_diff_ms']:.2f} "
                f"lag_vp={lag_vp:.1f}ms lag_vb={lag_vb:.1f}ms pitch={got_hz:.2f}Hz (exp {expected_hz:.2f}Hz)"
            )

    def test_build_practice_stems_prunes_stale_shifted_dirs(self) -> None:
        from pianosheet.piano_sep import build_practice_stems_from_wavs

        sr = 44100
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stems_dir = root / "stems"
            stale_dir = stems_dir / "shift_m3"
            stale_dir.mkdir(parents=True, exist_ok=True)
            (stale_dir / "vocals.mp3").write_bytes(b"stale")
            (stale_dir / "meta.json").write_text("{}", encoding="utf-8")

            raw_dir = root / "raw"
            raw_dir.mkdir(parents=True, exist_ok=True)
            t = np.linspace(0, 0.5, int(0.5 * sr), endpoint=False, dtype=np.float32)
            tone = np.stack([0.2 * np.sin(2 * np.pi * 440 * t), 0.2 * np.sin(2 * np.pi * 440 * t)], axis=1)
            voc_w = raw_dir / "song_(Vocals).wav"
            pno_w = raw_dir / "song_(Piano).wav"
            sf.write(str(voc_w), tone, sr, subtype="PCM_16")
            sf.write(str(pno_w), tone, sr, subtype="PCM_16")

            build_practice_stems_from_wavs([voc_w, pno_w], stems_dir, "piano", "test-model")
            self.assertFalse(stale_dir.exists(), "Stale shift_* directory must be pruned on re-extraction")


def run_self_test() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(StemsShiftTests)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(run_self_test())
