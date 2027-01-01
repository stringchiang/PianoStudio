"""Shared MuseScore 4 CLI renderer for PDF, Piano WAV, and synced L/R comparison WAV."""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path

from pianosheet.common import (
    SLOTS_PER_BEAT,
    MeasureInfo,
    get_musescore_exe,
    subprocess_text_kwargs,
)


def pdf_page_count(pdf_path: Path) -> int:
    data = pdf_path.read_bytes()
    return len(re.findall(rb"/Type\s*/Page(?![s])", data))


def render_pdf(
    xml_path: Path,
    pdf_path: Path,
    timeout_s: int = 300,
    style_path: Path | None = None,
) -> dict:
    """Render MusicXML to PDF via MuseScore 4 CLI and verify file integrity."""
    ms_exe = get_musescore_exe()
    if not ms_exe.is_file():
        return {"skipped": f"MuseScore not installed ({ms_exe})", "missing_dependency": True}
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(ms_exe)]
    if style_path is not None:
        cmd.extend(["-S", str(style_path.resolve())])
    cmd.extend(["-o", str(pdf_path.resolve()), str(xml_path.resolve())])
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            **subprocess_text_kwargs(),
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"MuseScore PDF timeout (>{timeout_s}s)"}
    if not pdf_path.is_file():
        return {"ok": False, "exit": proc.returncode, "error": (proc.stderr or "").strip()[:300]}
    data = pdf_path.read_bytes()
    pages = pdf_page_count(pdf_path)
    ok = proc.returncode == 0 and len(data) > 10 * 1024 and data[:5] == b"%PDF-" and pages >= 1
    return {
        "ok": ok,
        "exit": proc.returncode,
        "size_bytes": len(data),
        "pages": pages,
        "error": "" if ok else f"exit={proc.returncode} size={len(data)} pages={pages}",
    }


def _rms(arr) -> float:
    import numpy as np

    if arr.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(arr.astype(np.float64) ** 2)))


def _peak_normalize(arr, target_peak: float):
    import numpy as np

    peak = float(np.max(np.abs(arr))) if arr.size else 0.0
    if peak < 1e-6:
        return arr.astype(np.float32)
    return (arr.astype(np.float32) * (target_peak / peak)).astype(np.float32)


def _render_raw_wav(xml_path: Path, wav_path: Path, timeout_s: int = 300) -> tuple[bool, int, str]:
    ms_exe = get_musescore_exe()
    try:
        proc = subprocess.run(
            [str(ms_exe), "-o", str(wav_path.resolve()), str(xml_path.resolve())],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            **subprocess_text_kwargs(),
        )
    except subprocess.TimeoutExpired:
        return False, -1, f"MuseScore WAV timeout (>{timeout_s}s)"
    ok = proc.returncode == 0 and wav_path.is_file() and wav_path.stat().st_size > 1024
    return ok, proc.returncode, (proc.stderr or "").strip()[:300]


def render_wav(xml_path: Path, wav_path: Path, timeout_s: int = 300) -> dict:
    """Render MusicXML to a stereo 44.1kHz PCM_16 Piano WAV via MuseScore 4 CLI."""
    import soundfile as sf

    ms_exe = get_musescore_exe()
    if not ms_exe.is_file():
        return {"skipped": f"MuseScore not installed ({ms_exe})", "missing_dependency": True}
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        tmp_wav = Path(td) / "raw.wav"
        ok, code, err = _render_raw_wav(xml_path, tmp_wav, timeout_s=timeout_s)
        if not ok:
            return {"ok": False, "exit": code, "error": err or "WAV not generated"}
        data, sr = sf.read(str(tmp_wav), always_2d=True)
        sf.write(str(wav_path), data, sr, subtype="PCM_16")
        rms_val = _rms(data)
        return {
            "ok": True,
            "sample_rate": int(sr),
            "channels": int(data.shape[1]),
            "duration_s": round(len(data) / sr, 3),
            "rms": round(rms_val, 5),
            "size_bytes": wav_path.stat().st_size,
        }


def compute_sync_shift_s(first_measure: MeasureInfo) -> float:
    """Compute seconds to shift synced MusicXML WAV so measure 0 matches real audio."""
    wav_active_start_s = (first_measure.leading_rest_slots / SLOTS_PER_BEAT) * (
        60.0 / first_measure.local_bpm
    )
    return round(first_measure.start_s - wav_active_start_s, 6)


def build_sync_map(
    measures: list[MeasureInfo],
    bpm: float,
    compare_shift_s: float = 0.0,
) -> dict:
    """Build per-measure whole-note <-> real-audio-second map for OSMD live cursor sync."""
    return {
        "bpm": round(bpm),
        "bpm_raw": bpm,
        "compare_shift_s": round(compare_shift_s, 4),
        "measures": [
            {
                "index": m.index,
                "score_start_wn": round(m.slot_start / 16.0, 6),
                "score_end_wn": round(m.slot_end / 16.0, 6),
                "active_start_wn": round(m.active_slot_start / 16.0, 6),
                "active_end_wn": round(m.active_slot_end / 16.0, 6),
                "audio_start_s": round(m.start_s, 4),
                "audio_end_s": round(m.end_s, 4),
            }
            for m in measures
        ],
    }


def render_compare_wav(
    synced_xml_path: Path,
    original_audio_path: Path,
    out_wav_path: Path,
    first_measure: MeasureInfo,
    sr: int = 44100,
    timeout_s: int = 300,
) -> dict:
    """Render time-synced stereo comparison WAV: Left = Original, Right = Generated Piano."""
    import librosa
    import numpy as np
    import soundfile as sf

    ms_exe = get_musescore_exe()
    if not ms_exe.is_file():
        return {"skipped": f"MuseScore not installed ({ms_exe})", "missing_dependency": True}
    if not original_audio_path.is_file():
        return {"ok": False, "error": f"Original audio missing: {original_audio_path}"}

    out_wav_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        tmp_wav = Path(td) / "synced.wav"
        ok, code, err = _render_raw_wav(synced_xml_path, tmp_wav, timeout_s=timeout_s)
        if not ok:
            return {"ok": False, "exit": code, "error": err or "Synced WAV not generated"}
        piano_data, p_sr = sf.read(str(tmp_wav), always_2d=True)
        piano_mono = piano_data.mean(axis=1).astype(np.float32)
        if p_sr != sr:
            piano_mono = librosa.resample(piano_mono, orig_sr=p_sr, target_sr=sr)

    orig_mono, _ = librosa.load(str(original_audio_path), sr=sr, mono=True)
    orig_mono = orig_mono.astype(np.float32)

    shift_s = compute_sync_shift_s(first_measure)
    shift_samples = int(round(shift_s * sr))
    if shift_samples > 0:
        piano_aligned = np.concatenate([np.zeros(shift_samples, dtype=np.float32), piano_mono])
    elif shift_samples < 0:
        trim = min(len(piano_mono), -shift_samples)
        piano_aligned = piano_mono[trim:]
    else:
        piano_aligned = piano_mono

    target_len = max(len(orig_mono), len(piano_aligned))
    left = np.zeros(target_len, dtype=np.float32)
    right = np.zeros(target_len, dtype=np.float32)
    left[: len(orig_mono)] = _peak_normalize(orig_mono, 0.65)
    right[: len(piano_aligned)] = _peak_normalize(piano_aligned, 0.85)

    stereo = np.stack([left, right], axis=1)
    sf.write(str(out_wav_path), stereo, sr, subtype="PCM_16")
    return {
        "ok": True,
        "sample_rate": int(sr),
        "duration_s": round(target_len / sr, 3),
        "orig_duration_s": round(len(orig_mono) / sr, 3),
        "piano_duration_s": round(len(piano_aligned) / sr, 3),
        "shift_s": round(shift_s, 4),
        "orig_rms": round(_rms(left), 5),
        "piano_rms": round(_rms(right), 5),
        "size_bytes": out_wav_path.stat().st_size,
    }
