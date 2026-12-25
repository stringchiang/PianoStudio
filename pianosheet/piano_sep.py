"""Piano stem separation adapter via audio-separator (BS-RoFormer) inside .venv-track-a."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from pianosheet.common import (
    NO_PIANO_RMS_GATE,
    TRACK_A_MODELS_DIR,
    TRACK_A_VENV_PYTHON,
    PianoSheetError,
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
    if not TRACK_A_VENV_PYTHON.is_file():
        raise PianoSheetError(f"Track A venv missing: {TRACK_A_VENV_PYTHON}")
    TRACK_A_MODELS_DIR.mkdir(parents=True, exist_ok=True)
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
            str(TRACK_A_VENV_PYTHON),
            "-c",
            script,
            str(audio_path.resolve()),
            str(tmp_out.resolve()),
            str(TRACK_A_MODELS_DIR.resolve()),
            model_name,
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_s,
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

    if not piano_wav.is_file() or force:
        tmp_dir = song_out / "_sep_tmp"
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
        try:
            stem_path = _run_audio_separator(audio_path, tmp_dir, chosen_model, keywords)
            shutil.move(str(stem_path), str(piano_wav))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    # No-piano energy gate
    warnings: list[str] = []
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
        "warnings": warnings,
    }
