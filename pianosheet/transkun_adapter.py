"""Transkun V2 adapter (subprocess inside isolated .venv-track-a)."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from pianosheet.common import (
    PianoSheetError,
    detect_torch_device,
    file_sha256,
    get_python_exe,
    subprocess_text_kwargs,
)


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
    device: str = "auto",
    force: bool = False,
    timeout_s: int = 1200,
) -> Path:
    """Run Transkun V2 transcription in .venv-track-a -> MIDI file (cached)."""
    if not piano_audio_path.is_file():
        raise PianoSheetError(f"Piano audio missing: {piano_audio_path}")
    piano_hash = file_sha256(piano_audio_path)
    cache_meta_path = out_mid_path.with_name(f"{out_mid_path.name}.cache.json")
    if (
        not force
        and out_mid_path.is_file()
        and out_mid_path.stat().st_size > 0
        and cache_meta_path.is_file()
    ):
        try:
            c_meta = json.loads(cache_meta_path.read_text(encoding="utf-8"))
            if c_meta.get("piano_sha256") == piano_hash:
                return out_mid_path
        except (OSError, json.JSONDecodeError):
            pass
    py_exe = get_python_exe("track_a")
    if not py_exe.is_file():
        raise PianoSheetError(f"Track A venv missing: {py_exe}")

    resolved_device = detect_torch_device(device)
    out_mid_path.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    with tempfile.TemporaryDirectory() as td:
        in_wav = _ensure_wav_input(piano_audio_path, Path(td))
        cmd = [
            str(py_exe),
            "-m",
            "transkun.transcribe",
            str(in_wav.resolve()),
            str(out_mid_path.resolve()),
            "--device",
            resolved_device,
        ]
        proc = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            **subprocess_text_kwargs(),
        )
    if proc.returncode != 0 or not out_mid_path.is_file() or out_mid_path.stat().st_size == 0:
        tail = (proc.stderr or proc.stdout or "").strip()[-1500:]
        raise PianoSheetError(f"Transkun failed (exit={proc.returncode}): {tail}")
    tmp_cache = cache_meta_path.with_name(f"{cache_meta_path.name}.tmp")
    tmp_cache.write_text(
        json.dumps({"piano_sha256": piano_hash}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(str(tmp_cache), str(cache_meta_path))
    return out_mid_path


def load_transkun_notes(
    mid_path: Path,
    min_velocity: int = 20,
    min_dur_s: float = 0.045,
    max_pedal_extend_s: float = 2.5,
) -> tuple[list[dict], dict]:
    """Read Transkun MIDI, filter bleed/ghost notes, and compute CC64 pedal_end_s."""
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

    # Sustain pedal (CC 64) intervals and stats
    cc64 = sorted(
        (float(cc.time), int(cc.value))
        for inst in pm.instruments
        for cc in inst.control_changes
        if int(cc.number) == 64
    )
    total_dur = max([n["end_s"] for n in kept] or [pm.get_end_time() or 0.0])
    down_time = 0.0
    pedal_intervals: list[tuple[float, float]] = []
    if cc64 and total_dur > 0:
        is_down = False
        down_start = 0.0
        for t, val in cc64:
            if not is_down and val >= 64:
                is_down = True
                down_start = t
            elif is_down and val < 64:
                is_down = False
                if t > down_start:
                    pedal_intervals.append((down_start, t))
                    down_time += t - down_start
        if is_down:
            t_end = min(down_start + max_pedal_extend_s, total_dur)
            if t_end > down_start:
                pedal_intervals.append((down_start, t_end))
                down_time += t_end - down_start

    # Precompute next same-pitch onset time for every kept note
    by_pitch: dict[int, list[dict]] = {}
    for n in kept:
        by_pitch.setdefault(n["pitch_midi"], []).append(n)
    next_same_pitch: dict[int, float | None] = {}
    for grp in by_pitch.values():
        grp.sort(key=lambda x: x["start_s"])
        for i, n in enumerate(grp):
            next_same_pitch[id(n)] = grp[i + 1]["start_s"] if i + 1 < len(grp) else None

    # Compute pedal_end_s without mutating true finger-held end_s
    pedal_extended_raw = 0
    for n in kept:
        start_s = n["start_s"]
        end_s = n["end_s"]
        pedal_end_s = end_s
        for t_down, t_up in pedal_intervals:
            if t_down - 0.04 <= end_s <= t_up:
                cand = min(t_up, start_s + max_pedal_extend_s)
                nxt = next_same_pitch.get(id(n))
                if nxt is not None:
                    cand = min(cand, nxt)
                pedal_end_s = max(end_s, cand)
                break
        n["pedal_end_s"] = pedal_end_s
        if pedal_end_s > end_s + 0.05:
            pedal_extended_raw += 1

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
        "pedal_extended_raw": pedal_extended_raw,
        "pedal_intervals": [[round(s, 4), round(e, 4)] for s, e in pedal_intervals],
    }
    return kept, stats
