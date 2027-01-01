"""Real stem audio reconstruction, ducking, title cards, and MP4 assembly."""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFont

from pianosheet.common import PianoSheetError, validate_song_id
from tools.guide_builder.subtitles import escape_ffmpeg_filter_path, merge_srts, write_ass_and_srt

OUT_WIDTH = 1920
OUT_HEIGHT = 1080
CAPTURE_HEIGHT = 960
SAMPLE_RATE = 48000
WIN_FONT_BOLD = Path(r"C:\Windows\Fonts\msjhbd.ttc")
WIN_FONT_REG = Path(r"C:\Windows\Fonts\msjh.ttc")


def resolve_audio_source(event: dict[str, Any], results_root: Path) -> dict[str, Any]:
    """Map a recorded audio event strictly to its canonical PianoStudio audio file(s)."""
    source = str(event.get("source") or "stems")
    song_id = str(event.get("song_id") or "")
    track = str(event.get("track") or "track-a")
    variant_key = event.get("variant_key")
    try:
        validate_song_id(song_id)
        if variant_key:
            validate_song_id(str(variant_key))
    except PianoSheetError as exc:
        raise ValueError(str(exc)) from exc

    rr_resolved = results_root.resolve()

    def _check_inside(p: Path) -> Path:
        if not p.resolve().is_relative_to(rr_resolved):
            raise ValueError(f"Resolved audio path escapes results_root: {p}")
        return p

    if source == "stems":
        sdir = rr_resolved / "v2-track-a" / song_id / "stems"
        return {
            "kind": "stems",
            "paths": {
                "vocals": _check_inside(sdir / "vocals.mp3"),
                "piano": _check_inside(sdir / "piano.mp3"),
                "band": _check_inside(sdir / "band.mp3"),
            },
        }
    if source == "piano":
        if track == "variants" and variant_key:
            path = rr_resolved / "v2-variants" / song_id / str(variant_key) / f"{song_id}.piano.wav"
        elif track == "track-b":
            path = rr_resolved / "v2-track-b" / song_id / f"{song_id}.piano.wav"
        else:
            path = rr_resolved / "v2-track-a" / song_id / f"{song_id}.piano.wav"
        return {"kind": "file", "path": _check_inside(path)}
    if source == "compare":
        sub = "v2-track-b" if track == "track-b" else "v2-track-a"
        return {"kind": "file", "path": _check_inside(rr_resolved / sub / song_id / f"{song_id}.compare.wav")}
    raise ValueError(f"Unsupported audio source: {source!r}")


def _decode_to_stereo_48k(path: Path, cache: dict[Path, np.ndarray], speed: float = 1.0) -> np.ndarray:
    cache_key = (path, round(speed, 3))
    if cache_key in cache:  # type: ignore[operator]
        return cache[cache_key]  # type: ignore[index]
    if not path.is_file():
        raise FileNotFoundError(f"Missing guide audio input: {path}")
    tmp_wav = path.parent / f"._gb_dec_{abs(hash(str(cache_key)))}.wav"
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(path)]
    if abs(speed - 1.0) >= 0.01:
        cmd += ["-af", f"atempo={speed:.4f}"]
    cmd += ["-ac", "2", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_f32le", str(tmp_wav)]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    try:
        if res.returncode != 0:
            raise RuntimeError(f"ffmpeg decode failed for {path}: {res.stderr.strip()}")
        data, _ = sf.read(str(tmp_wav), dtype="float32", always_2d=True)
    finally:
        if tmp_wav.exists():
            tmp_wav.unlink()
    cache[cache_key] = data  # type: ignore[index]
    return data


def _build_duck_envelope(total_samples: int, cues: list[dict[str, Any]]) -> np.ndarray:
    """Return smooth gain envelope: -20 dB (0.10) during narration, -6 dB (0.50) during demos."""
    duck_gain = 10 ** (-20.0 / 20.0)
    demo_gain = 10 ** (-6.0 / 20.0)
    env = np.full(total_samples, demo_gain, dtype=np.float32)
    for cue in cues:
        if cue.get("is_demo") or not str(cue.get("text") or "").strip():
            continue
        i0 = max(0, int(float(cue["start_s"]) * SAMPLE_RATE))
        i1 = min(total_samples, int(float(cue["end_s"]) * SAMPLE_RATE))
        if i1 > i0:
            env[i0:i1] = duck_gain
    # Smooth with a short 0.12 s moving average box filter (~0.3 s gentle transition)
    win = max(1, int(0.12 * SAMPLE_RATE))
    if total_samples > win:
        kernel = np.ones(win, dtype=np.float32) / float(win)
        env = np.convolve(env, kernel, mode="same")
    return env


def _build_music_bed(
    total_samples: int,
    audio_events: list[dict[str, Any]],
    results_root: Path,
) -> np.ndarray:
    bed = np.zeros((total_samples, 2), dtype=np.float32)
    if not audio_events:
        return bed
    events = sorted(audio_events, key=lambda e: float(e.get("t", 0.0)))
    cache: dict[Any, np.ndarray] = {}

    playing = False
    song_id = ""
    track = "track-a"
    variant_key: str | None = None
    source = "stems"
    gains = {"vocals": 1.0, "piano": 0.0, "band": 1.0}
    speed = 1.0
    song_offset_s = 0.0
    seg_start_s = 0.0

    def _render_segment(t0_s: float, t1_s: float) -> None:
        nonlocal song_offset_s
        if not playing or not song_id or t1_s <= t0_s:
            return
        i0 = max(0, int(round(t0_s * SAMPLE_RATE)))
        i1 = min(total_samples, int(round(t1_s * SAMPLE_RATE)))
        n = i1 - i0
        if n <= 0:
            return
        src_info = resolve_audio_source(
            {
                "source": source,
                "song_id": song_id,
                "track": track,
                "variant_key": variant_key,
            },
            results_root,
        )
        # Convert song offset to time-stretched file offset
        src_off = max(0, int(round((song_offset_s / max(0.25, speed)) * SAMPLE_RATE)))
        if src_info["kind"] == "stems":
            mix = np.zeros((n, 2), dtype=np.float32)
            for k in ("vocals", "piano", "band"):
                g = float(gains.get(k, 0.0))
                if g <= 0.001:
                    continue
                arr = _decode_to_stereo_48k(src_info["paths"][k], cache, speed=speed)
                if arr.shape[0] <= src_off:
                    continue
                chunk = arr[src_off : src_off + n]
                mix[: chunk.shape[0]] += chunk * g
            bed[i0:i1] += mix
        else:
            arr = _decode_to_stereo_48k(src_info["path"], cache, speed=speed)
            if arr.shape[0] > src_off:
                chunk = arr[src_off : src_off + n]
                bed[i0 : i0 + chunk.shape[0]] += chunk
        song_offset_s += (t1_s - t0_s) * speed

    for ev in events:
        t = max(0.0, float(ev.get("t", 0.0)))
        if playing:
            _render_segment(seg_start_s, t)
        kind = ev["kind"]
        if kind == "source_change":
            if ev.get("song_id"):
                song_id = str(ev["song_id"])
            if ev.get("track"):
                track = str(ev["track"])
            if "variant_key" in ev:
                variant_key = ev["variant_key"]
            if ev.get("source"):
                source = str(ev["source"])
            if "offset_s" in ev:
                song_offset_s = float(ev["offset_s"])
        elif kind == "preset":
            if ev.get("source"):
                source = str(ev["source"])
            if "v" in ev:
                gains["vocals"] = float(ev["v"]) / 100.0 if float(ev["v"]) > 1.0 else float(ev["v"])
            if "p" in ev:
                gains["piano"] = float(ev["p"]) / 100.0 if float(ev["p"]) > 1.0 else float(ev["p"])
            if "b" in ev:
                gains["band"] = float(ev["b"]) / 100.0 if float(ev["b"]) > 1.0 else float(ev["b"])
        elif kind == "gain":
            for k_short, k_long in (("v", "vocals"), ("p", "piano"), ("b", "band")):
                if k_short in ev:
                    val = float(ev[k_short])
                    gains[k_long] = val / 100.0 if val > 1.0 else val
                elif k_long in ev:
                    val = float(ev[k_long])
                    gains[k_long] = val / 100.0 if val > 1.0 else val
        elif kind == "speed":
            speed = max(0.5, min(1.5, float(ev.get("speed", 1.0))))
        elif kind == "seek":
            if "offset_s" in ev:
                song_offset_s = max(0.0, float(ev["offset_s"]))
            elif "delta_s" in ev:
                song_offset_s = max(0.0, song_offset_s + float(ev["delta_s"]))
        elif kind == "play":
            if ev.get("song_id"):
                song_id = str(ev["song_id"])
            if ev.get("track"):
                track = str(ev["track"])
            if "variant_key" in ev:
                variant_key = ev["variant_key"]
            if ev.get("source"):
                source = str(ev["source"])
            if "offset_s" in ev:
                song_offset_s = max(0.0, float(ev["offset_s"]))
            playing = True
        elif kind == "pause":
            playing = False
        elif kind == "stop":
            playing = False
            song_offset_s = 0.0
        seg_start_s = t

    if playing:
        _render_segment(seg_start_s, total_samples / float(SAMPLE_RATE))

    return bed


def _build_narration_track(total_samples: int, cues: list[dict[str, Any]]) -> np.ndarray:
    vox = np.zeros((total_samples, 2), dtype=np.float32)
    cache: dict[Any, np.ndarray] = {}
    for cue in cues:
        wp = cue.get("wav_path")
        if not wp or cue.get("is_demo"):
            continue
        p = Path(wp)
        if not p.is_file():
            raise FileNotFoundError(f"Missing guide narration WAV: {p}")
        arr = _decode_to_stereo_48k(p, cache, speed=1.0)
        i0 = max(0, int(round(float(cue["start_s"]) * SAMPLE_RATE)))
        n = min(arr.shape[0], total_samples - i0)
        if n > 0:
            vox[i0 : i0 + n] += arr[:n]
    return vox


def detect_sync_flash_offset(video_path: Path, max_scan_s: float = 4.0) -> float:
    """Detect the end timestamp of the magenta sync flash injected at scene start."""
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-t",
        f"{max_scan_s:.2f}",
        "-i",
        str(video_path),
        "-vf",
        "scale=64:32",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "pipe:1",
    ]
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=r_frame_rate",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ],
        capture_output=True, text=True, timeout=120,
    )
    fps = 24.0
    if probe.returncode == 0 and probe.stdout.strip():
        rate_str = probe.stdout.strip()
        if "/" in rate_str:
            a, b = rate_str.split("/")
            fps = float(a) / max(1.0, float(b))
        else:
            fps = float(rate_str)

    res = subprocess.run(cmd, capture_output=True, timeout=120)
    if res.returncode != 0 or not res.stdout:
        return 0.0
    frame_bytes = 64 * 32 * 3
    n_frames = len(res.stdout) // frame_bytes
    last_flash = -1
    for i in range(n_frames):
        buf = np.frombuffer(res.stdout[i * frame_bytes : (i + 1) * frame_bytes], dtype=np.uint8)
        rgb = buf.reshape((-1, 3)).mean(axis=0)
        # Magenta flash: strong R & B, low G
        if rgb[0] > 180 and rgb[2] > 180 and rgb[1] < 80:
            last_flash = i
        elif last_flash >= 0:
            return round((i + 1) / fps, 4)
    return 0.0


def _probe_duration(path: Path) -> float:
    res = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ],
        capture_output=True, text=True, check=True, timeout=120,
    )
    return float(res.stdout.strip())


def mix_scene(scene_dir: Path, results_root: Path, out_mp4: Path) -> Path:
    """Pad raw capture to 1920x1080, burn bottom-strip ASS subtitles, and mix real audio."""
    tl_path = scene_dir / "scene_timeline.json"
    tl = json.loads(tl_path.read_text(encoding="utf-8"))
    raw_video = Path(tl["metadata"]["raw_video"])
    cues = tl.get("cues", [])
    audio_events = tl.get("audio_events", [])

    flash_off = detect_sync_flash_offset(raw_video)
    raw_dur = _probe_duration(raw_video)
    scene_dur = max(0.5, raw_dur - flash_off)
    if tl["metadata"].get("duration_s"):
        scene_dur = min(scene_dur, float(tl["metadata"]["duration_s"]) + 0.35)

    total_samples = int(math.ceil(scene_dur * SAMPLE_RATE))
    vox = _build_narration_track(total_samples, cues)
    bed = _build_music_bed(total_samples, audio_events, results_root)
    env = _build_duck_envelope(total_samples, cues)[:, None]
    mixed = np.clip(vox + bed * env, -0.98, 0.98)

    mix_wav = scene_dir / "mix.wav"
    sf.write(str(mix_wav), mixed, SAMPLE_RATE, subtype="PCM_16")

    ass_path = scene_dir / "sub.ass"
    srt_path = scene_dir / "sub.srt"
    write_ass_and_srt(cues, ass_path, srt_path)

    ass_esc = escape_ffmpeg_filter_path(ass_path.resolve())
    fonts_esc = escape_ffmpeg_filter_path(Path(r"C:\Windows\Fonts"))
    vf = (
        f"scale={OUT_WIDTH}:{CAPTURE_HEIGHT}:flags=lanczos,"
        f"pad={OUT_WIDTH}:{OUT_HEIGHT}:0:0:#0b1220,"
        f"ass='{ass_esc}':fontsdir='{fonts_esc}'"
    )
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{flash_off:.4f}",
        "-i", str(raw_video),
        "-i", str(mix_wav),
        "-t", f"{scene_dur:.4f}",
        "-vf", vf,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "medium",
        "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE),
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg mix_scene failed:\n{res.stderr.strip()}")
    return out_mp4


def render_title_card(
    title: str,
    subtitle: str,
    out_png: Path,
    duration_s: float,
    out_mp4: Path,
    eyebrow: str = "PianoStudio 使用教學",
) -> Path:
    """Render a 1920x1080 title/chapter/outro card matching PianoStudio's dark theme."""
    img = Image.new("RGB", (OUT_WIDTH, OUT_HEIGHT), (15, 23, 42))
    draw = ImageDraw.Draw(img)
    # Subtle accent bar & border glow
    draw.rectangle([0, 0, OUT_WIDTH, 10], fill=(56, 189, 248))
    draw.rectangle([0, OUT_HEIGHT - 10, OUT_WIDTH, OUT_HEIGHT], fill=(56, 189, 248))
    draw.rounded_rectangle(
        [140, 170, OUT_WIDTH - 140, OUT_HEIGHT - 170],
        radius=28,
        outline=(51, 65, 85),
        width=3,
        fill=(19, 30, 50),
    )

    f_eye = ImageFont.truetype(str(WIN_FONT_BOLD), 34)
    f_title = ImageFont.truetype(str(WIN_FONT_BOLD), 78)
    f_sub = ImageFont.truetype(str(WIN_FONT_REG), 40)

    cx = OUT_WIDTH // 2
    draw.text((cx, 330), eyebrow, fill=(56, 189, 248), font=f_eye, anchor="mm")
    draw.text((cx, 515), title, fill=(248, 250, 252), font=f_title, anchor="mm")
    draw.text((cx, 665), subtitle, fill=(148, 163, 184), font=f_sub, anchor="mm")

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out_png))

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    fade_out_start = max(0.0, duration_s - 0.35)
    vf = f"fade=t=in:st=0:d=0.35,fade=t=out:st={fade_out_start:.2f}:d=0.35"
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-loop", "1", "-i", str(out_png),
        "-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate={SAMPLE_RATE}",
        "-t", f"{duration_s:.2f}",
        "-vf", vf,
        "-r", "24",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE),
        "-shortest",
        str(out_mp4),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg title card failed:\n{res.stderr.strip()}")
    return out_mp4


def concat_scenes(
    scene_mp4s: list[Path],
    out_mp4: Path,
    out_srt: Path,
    scene_srts: list[Path | None],
) -> Path:
    """Concatenate mixed scene MP4s and merge their SRT tracks with exact cumulative offsets."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    list_file = out_mp4.parent / f"._concat_{out_mp4.stem}.txt"
    lines: list[str] = []
    srt_pairs: list[tuple[Path, float]] = []
    offset_s = 0.0
    for mp4, srt in zip(scene_mp4s, scene_srts):
        lines.append(f"file '{mp4.resolve().as_posix()}'")
        if srt is not None and srt.is_file():
            srt_pairs.append((srt, offset_s))
        offset_s += _probe_duration(mp4)
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0",
        "-i", str(list_file),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "medium",
        "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE),
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if res.returncode != 0:
            raise RuntimeError(f"ffmpeg concat_scenes failed:\n{res.stderr.strip()}")
    finally:
        if list_file.exists():
            list_file.unlink()

    merge_srts(srt_pairs, out_srt)
    return out_mp4
