"""Transkun V2 adapter (subprocess inside isolated .venv-track-a)."""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

from pianosheet.common import TRACK_A_VENV_PYTHON, PianoSheetError


def _ensure_wav_input(audio_path: Path, tmp_dir: Path) -> Path:
    """Convert non-WAV inputs (mp3/ogg/flac) to PCM_16 WAV to avoid sox/pydub quirks."""
    if audio_path.suffix.lower() == ".wav":
        return audio_path
    import librosa
    import soundfile as sf

    wav_path = tmp_dir / f"{audio_path.stem}_in.wav"
    data, sr = librosa.load(str(audio_path), sr=44100, mono=False)
    if data.ndim == 2:
        data = data.T  # (samples, channels)
    sf.write(str(wav_path), data, sr, subtype="PCM_16")
    return wav_path


def run_transkun(
    piano_audio_path: Path,
    out_mid_path: Path,
    device: str = "cuda",
    force: bool = False,
    timeout_s: int = 1200,
) -> Path:
    """Run Transkun V2 transcription in .venv-track-a -> MIDI file (cached)."""
    if out_mid_path.is_file() and out_mid_path.stat().st_size > 0 and not force:
        return out_mid_path
    if not TRACK_A_VENV_PYTHON.is_file():
        raise PianoSheetError(f"Track A venv missing: {TRACK_A_VENV_PYTHON}")
    if not piano_audio_path.is_file():
        raise PianoSheetError(f"Piano audio missing: {piano_audio_path}")

    out_mid_path.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    with tempfile.TemporaryDirectory() as td:
        in_wav = _ensure_wav_input(piano_audio_path, Path(td))
        cmd = [
            str(TRACK_A_VENV_PYTHON),
            "-m",
            "transkun.transcribe",
            str(in_wav.resolve()),
            str(out_mid_path.resolve()),
            "--device",
            device,
        ]
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout_s)
    if proc.returncode != 0 or not out_mid_path.is_file() or out_mid_path.stat().st_size == 0:
        tail = (proc.stderr or proc.stdout or "").strip()[-1500:]
        raise PianoSheetError(f"Transkun failed (exit={proc.returncode}): {tail}")
    return out_mid_path


def load_transkun_notes(
    mid_path: Path,
    min_velocity: int = 20,
    min_dur_s: float = 0.045,
) -> tuple[list[dict], dict]:
    """Read Transkun MIDI, filter bleed/ghost notes, and collect sustain pedal stats."""
    import pretty_midi

    if not mid_path.is_file():
        raise PianoSheetError(f"Transkun MIDI missing: {mid_path}")

    pm = pretty_midi.PrettyMIDI(str(mid_path))
    raw_all = [nt for inst in pm.instruments if not inst.is_drum for nt in inst.notes]
    kept: list[dict] = []
    dropped_vel = 0
    dropped_dur = 0
    dropped_rng = 0
    for nt in raw_all:
        pitch = int(nt.pitch)
        vel = int(nt.velocity)
        start = float(nt.start)
        end = float(nt.end)
        if not (21 <= pitch <= 108):
            dropped_rng += 1
            continue
        if vel < min_velocity:
            dropped_vel += 1
            continue
        if end - start < min_dur_s:
            dropped_dur += 1
            continue
        kept.append({"start_s": start, "end_s": end, "pitch_midi": pitch, "velocity": vel})

    kept.sort(key=lambda x: (x["start_s"], x["pitch_midi"], x["end_s"]))

    # Sustain pedal (CC 64) stats for proofread/report
    cc64 = sorted(
        (float(cc.time), int(cc.value))
        for inst in pm.instruments
        for cc in inst.control_changes
        if int(cc.number) == 64
    )
    total_dur = max([n["end_s"] for n in kept] or [pm.get_end_time() or 0.0])
    down_time = 0.0
    if cc64 and total_dur > 0:
        is_down = False
        last_t = 0.0
        for t, val in cc64:
            if is_down:
                down_time += max(0.0, t - last_t)
            is_down = val >= 64
            last_t = t
        if is_down:
            down_time += max(0.0, total_dur - last_t)

    stats = {
        "raw_notes": len(raw_all),
        "kept_notes": len(kept),
        "dropped_velocity": dropped_vel,
        "dropped_duration": dropped_dur,
        "dropped_range": dropped_rng,
        "min_velocity": min_velocity,
        "min_dur_s": min_dur_s,
        "n_pedal_events": len(cc64),
        "pedal_down_ratio": round(down_time / total_dur, 3) if total_dur > 0 else 0.0,
    }
    return kept, stats
