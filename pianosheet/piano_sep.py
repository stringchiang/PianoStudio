"""Piano stem separation adapter via audio-separator (BS-RoFormer) inside .venv-track-a."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from pianosheet.common import (
    NO_PIANO_RMS_GATE,
    PianoSheetError,
    get_ffmpeg_exe,
    get_python_exe,
    get_track_a_models_dir,
    subprocess_text_kwargs,
)

# Verified against audio-separator==0.49.2 model registry (2026-12-25)
DEFAULT_PIANO_MODEL = "BS-Roformer-SW.ckpt"  # 6-stem BS-RoFormer (vocals, drums, bass, guitar, piano, other)
DEFAULT_INSTRUMENTAL_MODEL = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"  # Vocals / Instrumental


def _rms_mono_any(path: Path) -> float:
    import librosa
    import numpy as np

    y, _sr = librosa.load(str(path), sr=44100, mono=True)
    if y.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(y.astype(np.float64) ** 2)))


def _run_audio_separator(
    audio_path: Path,
    tmp_out: Path,
    model_name: str,
    target_keywords: tuple[str, ...],
    timeout_s: int = 1200,
) -> Path:
    py_exe = get_python_exe("track_a")
    models_dir = get_track_a_models_dir()
    if not py_exe.is_file():
        raise PianoSheetError(f"Track A venv missing: {py_exe}")
    models_dir.mkdir(parents=True, exist_ok=True)
    tmp_out.mkdir(parents=True, exist_ok=True)

    script = (
        "import sys\n"
        "from audio_separator.separator import Separator\n"
        "audio, out_dir, model_dir, model_name = sys.argv[1:5]\n"
        "sep = Separator(output_dir=out_dir, model_file_dir=model_dir, output_format='WAV')\n"
        "sep.load_model(model_filename=model_name)\n"
        "files = sep.separate(audio)\n"
        "for f in files:\n"
        "    print('OUTPUT_STEM:' + f)\n"
    )
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(
        [
            str(py_exe),
            "-c",
            script,
            str(audio_path.resolve()),
            str(tmp_out.resolve()),
            str(models_dir.resolve()),
            model_name,
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        **subprocess_text_kwargs(),
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip()[-1500:]
        raise PianoSheetError(f"audio-separator failed (exit={proc.returncode}): {tail}")

    candidates = sorted(tmp_out.glob("*.wav"))
    if not candidates:
        raise PianoSheetError(f"audio-separator produced no WAV stems in {tmp_out}")

    # Pick stem matching target keywords (e.g. 'piano' or 'instrumental')
    for kw in target_keywords:
        matched = [p for p in candidates if kw in p.name.lower()]
        if matched:
            return matched[0]
    raise PianoSheetError(
        f"No stem matching {target_keywords} found in {[p.name for p in candidates]}"
    )


def _encode_wav_array_to_mp3(data, sr: int, out_mp3: Path) -> Path:
    """Encode a float32 stereo numpy array to 192 kbps MP3 via ffmpeg."""
    import numpy as np
    import soundfile as sf

    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    arr = np.asarray(data, dtype=np.float32)
    peak = float(np.max(np.abs(arr))) if arr.size else 0.0
    if peak > 0.98:
        arr = arr * (0.98 / peak)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False, dir=str(out_mp3.parent)) as tf:
        tmp_wav = Path(tf.name)
    try:
        sf.write(str(tmp_wav), arr, sr, subtype="PCM_16")
        proc = subprocess.run(
            [
                get_ffmpeg_exe(),
                "-y",
                "-v",
                "error",
                "-i",
                str(tmp_wav),
                "-codec:a",
                "libmp3lame",
                "-b:a",
                "192k",
                str(out_mp3),
            ],
            capture_output=True,
            text=True,
            timeout=180,
            **subprocess_text_kwargs(),
        )
        if proc.returncode != 0 or not out_mp3.is_file() or out_mp3.stat().st_size == 0:
            raise PianoSheetError(
                f"ffmpeg MP3 encode failed for {out_mp3.name}: {(proc.stderr or '').strip()[-400:]}"
            )
    finally:
        tmp_wav.unlink(missing_ok=True)
    return out_mp3


def build_practice_stems_from_wavs(
    stem_wavs: list[Path],
    stems_dir: Path,
    sep_mode: str,
    model_name: str,
) -> dict:
    """Build phase-locked practice stems (vocals/piano/band + no_piano/no_vocals MP3s)."""
    import numpy as np
    import soundfile as sf

    vocals_p: Path | None = None
    piano_p: Path | None = None
    band_ps: list[Path] = []

    for wp in stem_wavs:
        ln = wp.name.lower()
        if "(vocals)" in ln or "vocal" in ln:
            vocals_p = wp
        elif "(piano)" in ln or "piano" in ln:
            piano_p = wp
        elif sep_mode == "instrumental" and ("(instrumental)" in ln or "instrumental" in ln):
            piano_p = wp
        else:
            band_ps.append(wp)

    if vocals_p is None or piano_p is None:
        raise PianoSheetError(
            f"Cannot build practice stems: missing vocals or piano stem in {[p.name for p in stem_wavs]}"
        )

    def _load_stereo(p: Path) -> tuple[np.ndarray, int]:
        arr, sr_val = sf.read(str(p), dtype="float32", always_2d=True)
        if arr.shape[1] == 1:
            arr = np.repeat(arr, 2, axis=1)
        elif arr.shape[1] > 2:
            arr = arr[:, :2]
        return arr, int(sr_val)

    voc, sr = _load_stereo(vocals_p)
    pno, _sr2 = _load_stereo(piano_p)
    band_arrs = [_load_stereo(bp)[0] for bp in band_ps]

    all_arrs = [voc, pno] + band_arrs
    min_len = min(a.shape[0] for a in all_arrs)
    voc = voc[:min_len]
    pno = pno[:min_len]
    band: np.ndarray | None = None
    if band_arrs:
        band = np.zeros((min_len, 2), dtype=np.float32)
        for ba in band_arrs:
            band += ba[:min_len]

    # Shared headroom scaling so 100%+100%+100% sum never clips while preserving relative balance
    full_sum = voc + pno + (band if band is not None else 0.0)
    sum_peak = float(np.max(np.abs(full_sum))) if full_sum.size else 0.0
    if sum_peak > 0.98:
        scale = 0.98 / sum_peak
        voc = voc * scale
        pno = pno * scale
        if band is not None:
            band = band * scale

    no_piano = (voc + band) if band is not None else voc
    no_vocals = (pno + band) if band is not None else pno

    stems_dir.mkdir(parents=True, exist_ok=True)
    files: list[str] = []
    _encode_wav_array_to_mp3(voc, sr, stems_dir / "vocals.mp3")
    files.append("vocals.mp3")
    _encode_wav_array_to_mp3(pno, sr, stems_dir / "piano.mp3")
    files.append("piano.mp3")
    if band is not None:
        _encode_wav_array_to_mp3(band, sr, stems_dir / "band.mp3")
        files.append("band.mp3")
    _encode_wav_array_to_mp3(no_piano, sr, stems_dir / "no_piano.mp3")
    files.append("no_piano.mp3")
    _encode_wav_array_to_mp3(no_vocals, sr, stems_dir / "no_vocals.mp3")
    files.append("no_vocals.mp3")

    meta = {
        "mode": sep_mode,
        "model": model_name,
        "duration_s": round(min_len / max(1, sr), 3),
        "has_band": band is not None,
        "files": files,
    }
    meta_path = stems_dir / "stems.json"
    tmp_meta = meta_path.with_suffix(".json.tmp")
    tmp_meta.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(str(tmp_meta), str(meta_path))
    return meta


def separate_piano(
    audio_path: Path,
    song_out: Path,
    sep_mode: str = "piano",
    model_name: str | None = None,
    force: bool = False,
) -> dict:
    """Separate piano stem (or instrumental / passthrough) and run the no-piano energy gate."""
    if not audio_path.is_file():
        raise PianoSheetError(f"Audio file missing: {audio_path}")

    if sep_mode == "none":
        return {
            "mode": "none",
            "model": None,
            "piano_path": str(audio_path),
            "rms_ratio": 1.0,
            "stems_dir": None,
            "warnings": [],
        }

    if sep_mode not in {"piano", "instrumental"}:
        raise PianoSheetError(f"Unsupported sep_mode: {sep_mode!r} (expected none|piano|instrumental)")

    chosen_model = model_name or (
        DEFAULT_PIANO_MODEL if sep_mode == "piano" else DEFAULT_INSTRUMENTAL_MODEL
    )
    keywords = ("(piano)", "piano") if sep_mode == "piano" else ("(instrumental)", "instrumental")

    song_out.mkdir(parents=True, exist_ok=True)
    piano_wav = song_out / "piano.wav"
    stems_dir = song_out / "stems"
    warnings: list[str] = []

    if not piano_wav.is_file() or force:
        tmp_dir = song_out / "_sep_tmp"
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
        try:
            stem_path = _run_audio_separator(audio_path, tmp_dir, chosen_model, keywords)
            try:
                build_practice_stems_from_wavs(
                    sorted(tmp_dir.glob("*.wav")), stems_dir, sep_mode, chosen_model
                )
            except Exception as exc:
                warnings.append(f"Practice stems encode skipped: {type(exc).__name__}: {exc}")
            shutil.move(str(stem_path), str(piano_wav))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    # No-piano energy gate
    try:
        orig_rms = _rms_mono_any(audio_path)
        piano_rms = _rms_mono_any(piano_wav)
        ratio = (piano_rms / orig_rms) if orig_rms > 1e-6 else 0.0
    except Exception as exc:
        ratio = None
        warnings.append(f"No-piano RMS gate failed: {type(exc).__name__}: {exc}")
    else:
        if ratio < NO_PIANO_RMS_GATE:
            warnings.append(
                f"Low piano energy: piano/orig RMS = {ratio:.4f} < {NO_PIANO_RMS_GATE} "
                "(consider Track B for songs without a prominent piano part)"
            )

    return {
        "mode": sep_mode,
        "model": chosen_model,
        "piano_path": str(piano_wav),
        "rms_ratio": round(ratio, 4) if ratio is not None else None,
        "stems_dir": str(stems_dir) if (stems_dir / "stems.json").is_file() else None,
        "warnings": warnings,
    }


def extract_practice_stems(
    audio_path: Path,
    song_out: Path,
    sep_mode: str = "piano",
    model_name: str | None = None,
    force: bool = False,
) -> dict:
    """Extract practice stems for an already-converted song without touching sheets or MIDI."""
    if not audio_path.is_file():
        raise PianoSheetError(f"Audio file missing: {audio_path}")
    if sep_mode not in {"piano", "instrumental"}:
        raise PianoSheetError(f"Unsupported sep_mode for stems: {sep_mode!r}")

    stems_dir = song_out / "stems"
    meta_file = stems_dir / "stems.json"
    if meta_file.is_file() and not force:
        return json.loads(meta_file.read_text(encoding="utf-8"))

    chosen_model = model_name or (
        DEFAULT_PIANO_MODEL if sep_mode == "piano" else DEFAULT_INSTRUMENTAL_MODEL
    )
    keywords = ("(piano)", "piano") if sep_mode == "piano" else ("(instrumental)", "instrumental")

    song_out.mkdir(parents=True, exist_ok=True)
    tmp_dir = song_out / "_sep_tmp"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    try:
        stem_path = _run_audio_separator(audio_path, tmp_dir, chosen_model, keywords)
        meta = build_practice_stems_from_wavs(
            sorted(tmp_dir.glob("*.wav")), stems_dir, sep_mode, chosen_model
        )
        piano_wav = song_out / "piano.wav"
        if not piano_wav.is_file():
            shutil.move(str(stem_path), str(piano_wav))
        return meta
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
