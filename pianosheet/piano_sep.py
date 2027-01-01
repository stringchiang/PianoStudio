"""Piano stem separation adapter via audio-separator (BS-RoFormer) inside .venv-track-a."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from pianosheet.common import (
    NO_PIANO_RMS_GATE,
    PianoSheetError,
    file_sha256,
    get_ffmpeg_exe,
    get_python_exe,
    get_track_a_models_dir,
    subprocess_text_kwargs,
)

# Verified against audio-separator==0.49.2 model registry (2026-12-25)
DEFAULT_PIANO_MODEL = "BS-Roformer-SW.ckpt"  # 6-stem BS-RoFormer (vocals, drums, bass, guitar, piano, other)
DEFAULT_INSTRUMENTAL_MODEL = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"  # Vocals / Instrumental

SHIFT_TAG_RE = re.compile(r"^shift_([pm])([1-6])$")
_RUBBERBAND_AVAILABLE_CACHE: dict[str, bool] = {}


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


def _encode_wav_array_to_mp3(
    data,
    sr: int,
    out_mp3: Path,
    bitrate: str = "192k",
    *,
    normalize: bool = True,
) -> Path:
    """Encode a float32 stereo numpy array to MP3 via ffmpeg."""
    import numpy as np
    import soundfile as sf

    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    arr = np.asarray(data, dtype=np.float32)
    if normalize:
        peak = float(np.max(np.abs(arr))) if arr.size else 0.0
        if peak > 0.98:
            arr = arr * (0.98 / peak)
    else:
        arr = np.clip(arr, -1.0, 1.0)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False, dir=str(out_mp3.parent)) as tf:
        tmp_wav = Path(tf.name)
    tmp_mp3 = out_mp3.with_name(f".{out_mp3.stem}.tmp.mp3")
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
                str(bitrate),
                "-f",
                "mp3",
                str(tmp_mp3),
            ],
            capture_output=True,
            text=True,
            timeout=180,
            **subprocess_text_kwargs(),
        )
        if proc.returncode != 0 or not tmp_mp3.is_file() or tmp_mp3.stat().st_size == 0:
            raise PianoSheetError(
                f"ffmpeg MP3 encode failed for {out_mp3.name}: {(proc.stderr or '').strip()[-400:]}"
            )
        os.replace(str(tmp_mp3), str(out_mp3))
    finally:
        tmp_wav.unlink(missing_ok=True)
        tmp_mp3.unlink(missing_ok=True)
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

    def _resample_stereo(arr: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
        if orig_sr == target_sr or arr.size == 0:
            return arr
        try:
            import librosa

            resampled = librosa.resample(arr.T, orig_sr=orig_sr, target_sr=target_sr).T
            return np.asarray(resampled, dtype=np.float32)
        except Exception:
            import math
            from scipy.signal import resample_poly

            g = math.gcd(int(orig_sr), int(target_sr))
            up = int(target_sr) // g
            down = int(orig_sr) // g
            resampled = resample_poly(arr, up, down, axis=0)
            return np.asarray(resampled, dtype=np.float32)

    voc, sr = _load_stereo(vocals_p)
    pno, sr_pno = _load_stereo(piano_p)
    pno = _resample_stereo(pno, sr_pno, sr)
    band_arrs = []
    for bp in band_ps:
        b_arr, b_sr = _load_stereo(bp)
        band_arrs.append(_resample_stereo(b_arr, b_sr, sr))

    all_arrs = [voc, pno] + band_arrs
    min_len = min(a.shape[0] for a in all_arrs)
    voc = voc[:min_len]
    pno = pno[:min_len]
    band: np.ndarray | None = None
    if band_arrs:
        band = np.zeros((min_len, 2), dtype=np.float32)
        for ba in band_arrs:
            band += ba[:min_len]

    # Shared headroom scaling across all stems & derived mixes so nothing clips while preserving relative balance
    no_piano = (voc + band) if band is not None else voc
    no_vocals = (pno + band) if band is not None else pno
    full_sum = voc + pno + (band if band is not None else 0.0)
    peak_candidates = [full_sum, voc, pno, no_piano, no_vocals]
    if band is not None:
        peak_candidates.append(band)
    max_peak = max((float(np.max(np.abs(a))) if a.size else 0.0) for a in peak_candidates)
    if max_peak > 0.98:
        scale = 0.98 / max_peak
        voc = voc * scale
        pno = pno * scale
        if band is not None:
            band = band * scale
        no_piano = no_piano * scale
        no_vocals = no_vocals * scale

    stems_dir.mkdir(parents=True, exist_ok=True)
    # Prune any stale shifted stems from previous extractions
    for old_shift in stems_dir.glob("shift_*"):
        if old_shift.is_dir():
            shutil.rmtree(old_shift, ignore_errors=True)
    files: list[str] = []
    _encode_wav_array_to_mp3(voc, sr, stems_dir / "vocals.mp3", normalize=False)
    files.append("vocals.mp3")
    _encode_wav_array_to_mp3(pno, sr, stems_dir / "piano.mp3", normalize=False)
    files.append("piano.mp3")
    if band is not None:
        _encode_wav_array_to_mp3(band, sr, stems_dir / "band.mp3", normalize=False)
        files.append("band.mp3")
    _encode_wav_array_to_mp3(no_piano, sr, stems_dir / "no_piano.mp3", normalize=False)
    files.append("no_piano.mp3")
    _encode_wav_array_to_mp3(no_vocals, sr, stems_dir / "no_vocals.mp3", normalize=False)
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
    cache_meta_path = song_out / ".sep_cache.json"
    audio_hash = file_sha256(audio_path)
    warnings: list[str] = []

    cache_valid = False
    if not force and piano_wav.is_file() and cache_meta_path.is_file():
        try:
            c_meta = json.loads(cache_meta_path.read_text(encoding="utf-8"))
            cache_valid = (
                c_meta.get("audio_sha256") == audio_hash
                and c_meta.get("sep_mode") == sep_mode
                and c_meta.get("model") == chosen_model
            )
        except (OSError, json.JSONDecodeError):
            cache_valid = False

    if not cache_valid:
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
            tmp_cache = cache_meta_path.with_suffix(".json.tmp")
            tmp_cache.write_text(
                json.dumps(
                    {
                        "audio_sha256": audio_hash,
                        "sep_mode": sep_mode,
                        "model": chosen_model,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            os.replace(str(tmp_cache), str(cache_meta_path))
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


def shift_tag(semitones: int) -> str:
    """Return canonical directory tag (`shift_pN` / `shift_mN`) for non-zero semitones in [-6..6]."""
    if isinstance(semitones, bool) or not isinstance(semitones, int):
        raise PianoSheetError(f"Invalid semitones value: {semitones!r} (expected int in -6..6, non-zero)")
    if semitones == 0 or semitones < -6 or semitones > 6:
        raise PianoSheetError(f"Unsupported semitones shift: {semitones!r} (expected -6..6, non-zero)")
    return f"shift_p{semitones}" if semitones > 0 else f"shift_m{abs(semitones)}"


def parse_shift_tag(tag: str) -> int | None:
    """Parse canonical `shift_pN` / `shift_mN` directory tag back to signed semitones, or None."""
    if not isinstance(tag, str):
        return None
    m = SHIFT_TAG_RE.fullmatch(tag)
    if not m:
        return None
    sign = 1 if m.group(1) == "p" else -1
    return sign * int(m.group(2))


def _ensure_ffmpeg_rubberband(ffmpeg_exe: str) -> None:
    cached = _RUBBERBAND_AVAILABLE_CACHE.get(ffmpeg_exe)
    if cached is True:
        return
    try:
        proc = subprocess.run(
            [ffmpeg_exe, "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=30,
            **subprocess_text_kwargs(),
        )
    except FileNotFoundError as exc:
        raise PianoSheetError("找不到 ffmpeg，無法產生變調分軌") from exc
    has_rb = proc.returncode == 0 and any("rubberband" in line for line in (proc.stdout or "").splitlines())
    _RUBBERBAND_AVAILABLE_CACHE[ffmpeg_exe] = has_rb
    if not has_rb:
        raise PianoSheetError("目前環境的 ffmpeg 未內建 librubberband 濾鏡，無法產生變調分軌")


def _stem_source_fingerprint(stems_dir: Path) -> dict[str, list[int]]:
    fp: dict[str, list[int]] = {}
    for fn in ("vocals.mp3", "piano.mp3", "band.mp3"):
        p = stems_dir / fn
        if p.is_file():
            st = p.stat()
            fp[fn] = [int(st.st_size), int(st.st_mtime_ns)]
    return fp


def _run_rubberband_shift(
    ffmpeg_exe: str,
    src_mp3: Path,
    out_wav: Path,
    ratio: float,
    *,
    is_vocals: bool,
    timeout_s: int = 300,
) -> None:
    formant = "preserved" if is_vocals else "shifted"
    transients = "smooth" if is_vocals else "crisp"
    af = (
        f"rubberband=tempo=1:pitch={ratio:.8f}:formant={formant}"
        f":pitchq=quality:transients={transients}:channels=together"
    )
    proc = subprocess.run(
        [
            ffmpeg_exe,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src_mp3),
            "-af",
            af,
            "-ar",
            "44100",
            "-ac",
            "2",
            "-c:a",
            "pcm_f32le",
            str(out_wav),
        ],
        capture_output=True,
        text=True,
        timeout=timeout_s,
        **subprocess_text_kwargs(),
    )
    if proc.returncode != 0 or not out_wav.is_file() or out_wav.stat().st_size == 0:
        err = (proc.stderr or "").strip()[-400:]
        raise PianoSheetError(f"ffmpeg rubberband failed on {src_mp3.name}: {err}")


def build_shifted_stems(
    song_id: str,
    semitones: int,
    results_root: Path,
    *,
    audio_bitrate: str = "160k",
    force: bool = False,
) -> dict:
    """Build or return cached formant-preserving rubberband shifted stems for white-key playback."""
    import numpy as np
    import soundfile as sf

    from pianosheet.score_assets import _is_valid_segment, get_song_op_lock

    if not _is_valid_segment(song_id):
        raise PianoSheetError(f"Invalid song_id: {song_id!r}")
    tag = shift_tag(semitones)

    stems_dir = results_root / "v2-track-a" / song_id / "stems"
    out_dir = stems_dir / tag
    meta_path = out_dir / "meta.json"

    with get_song_op_lock(song_id):
        if not (stems_dir / "stems.json").is_file():
            raise PianoSheetError(f"找不到 {song_id} 的原調分軌，請先抽取練習分軌")
        voc_src = stems_dir / "vocals.mp3"
        pno_src = stems_dir / "piano.mp3"
        bnd_src = stems_dir / "band.mp3"
        if not voc_src.is_file() or not pno_src.is_file():
            raise PianoSheetError(f"{song_id} 缺少必要的原調 vocals.mp3 或 piano.mp3")

        has_band = bnd_src.is_file()
        expected_sources = _stem_source_fingerprint(stems_dir)
        expected_files = {"vocals": "vocals.mp3", "piano": "piano.mp3"}
        if has_band:
            expected_files["band"] = "band.mp3"

        if not force and meta_path.is_file():
            try:
                cached_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                cached_meta = None
            if (
                isinstance(cached_meta, dict)
                and cached_meta.get("semitones") == semitones
                and cached_meta.get("audio_bitrate") == str(audio_bitrate)
                and cached_meta.get("sources") == expected_sources
                and all((out_dir / fn).is_file() for fn in expected_files.values())
            ):
                return {
                    "song_id": song_id,
                    "semitones": semitones,
                    "shift_tag": tag,
                    "duration_s": float(cached_meta.get("duration_s") or 0.0),
                    "max_raw_len_diff_ms": float(cached_meta.get("max_raw_len_diff_ms") or 0.0),
                    "has_band": bool(cached_meta.get("has_band", has_band)),
                    "cached": True,
                    "stems_dir": str(out_dir),
                    "files": expected_files,
                }

        ffmpeg_exe = get_ffmpeg_exe()
        _ensure_ffmpeg_rubberband(ffmpeg_exe)
        ratio = 2.0 ** (semitones / 12.0)

        with tempfile.TemporaryDirectory(prefix=f"shift-{tag}-") as td:
            tdp = Path(td)
            voc_wav = tdp / "vocals.wav"
            pno_wav = tdp / "piano.wav"
            bnd_wav = tdp / "band.wav"

            _run_rubberband_shift(ffmpeg_exe, voc_src, voc_wav, ratio, is_vocals=True)
            _run_rubberband_shift(ffmpeg_exe, pno_src, pno_wav, ratio, is_vocals=False)
            if has_band:
                _run_rubberband_shift(ffmpeg_exe, bnd_src, bnd_wav, ratio, is_vocals=False)

            def _read_stereo(p: Path) -> tuple[np.ndarray, int]:
                arr, sr_val = sf.read(str(p), dtype="float32", always_2d=True)
                if arr.shape[1] == 1:
                    arr = np.repeat(arr, 2, axis=1)
                elif arr.shape[1] > 2:
                    arr = arr[:, :2]
                return arr, int(sr_val)

            voc_arr, sr = _read_stereo(voc_wav)
            pno_arr, _ = _read_stereo(pno_wav)
            bnd_arr: np.ndarray | None = None
            raw_lens = [voc_arr.shape[0], pno_arr.shape[0]]
            if has_band:
                bnd_arr, _ = _read_stereo(bnd_wav)
                raw_lens.append(bnd_arr.shape[0])

            min_len = min(raw_lens)
            max_raw_len_diff_ms = round(((max(raw_lens) - min_len) / max(1, sr)) * 1000.0, 3)

            voc_arr = voc_arr[:min_len]
            pno_arr = pno_arr[:min_len]
            if bnd_arr is not None:
                bnd_arr = bnd_arr[:min_len]

            full_sum = voc_arr + pno_arr + (bnd_arr if bnd_arr is not None else 0.0)
            peak_candidates = [full_sum, voc_arr, pno_arr]
            if bnd_arr is not None:
                peak_candidates.extend([bnd_arr, voc_arr + bnd_arr, pno_arr + bnd_arr])
            max_peak = max((float(np.max(np.abs(a))) if a.size else 0.0) for a in peak_candidates)
            if max_peak > 0.98:
                scale = 0.98 / max_peak
                voc_arr = voc_arr * scale
                pno_arr = pno_arr * scale
                if bnd_arr is not None:
                    bnd_arr = bnd_arr * scale

            out_dir.mkdir(parents=True, exist_ok=True)
            _encode_wav_array_to_mp3(voc_arr, sr, out_dir / "vocals.mp3", bitrate=str(audio_bitrate), normalize=False)
            _encode_wav_array_to_mp3(pno_arr, sr, out_dir / "piano.mp3", bitrate=str(audio_bitrate), normalize=False)
            if bnd_arr is not None:
                _encode_wav_array_to_mp3(bnd_arr, sr, out_dir / "band.mp3", bitrate=str(audio_bitrate), normalize=False)
            else:
                (out_dir / "band.mp3").unlink(missing_ok=True)

            duration_s = round(min_len / max(1, sr), 3)
            meta = {
                "semitones": semitones,
                "engine": "ffmpeg-rubberband",
                "formant_vocals": "preserved",
                "audio_bitrate": str(audio_bitrate),
                "duration_s": duration_s,
                "max_raw_len_diff_ms": max_raw_len_diff_ms,
                "has_band": bnd_arr is not None,
                "sources": expected_sources,
            }
            tmp_meta = meta_path.with_suffix(".json.tmp")
            tmp_meta.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(str(tmp_meta), str(meta_path))

            return {
                "song_id": song_id,
                "semitones": semitones,
                "shift_tag": tag,
                "duration_s": duration_s,
                "max_raw_len_diff_ms": max_raw_len_diff_ms,
                "has_band": bnd_arr is not None,
                "cached": False,
                "stems_dir": str(out_dir),
                "files": expected_files,
            }
