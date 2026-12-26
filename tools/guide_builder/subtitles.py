"""ASS (burned-in bottom strip) and SRT subtitle generators for PianoStudio guide videos."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape a Windows path for ffmpeg libass filters (forward slashes + escaped colon)."""
    s = str(path).replace("\\", "/")
    s = s.replace(":", r"\:")
    s = s.replace("'", r"\'")
    return s


def _fmt_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000.0)))
    hrs, rem = divmod(ms_total, 3600_000)
    mins, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def _fmt_ass_time(seconds: float) -> str:
    cs_total = max(0, int(round(seconds * 100.0)))
    hrs, rem = divmod(cs_total, 360_000)
    mins, rem = divmod(rem, 6000)
    secs, cs = divmod(rem, 100)
    return f"{hrs:d}:{mins:02d}:{secs:02d}.{cs:02d}"


def _esc_ass_text(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def write_ass_and_srt(
    cues: list[dict[str, Any]],
    ass_path: Path,
    srt_path: Path,
    time_offset_s: float = 0.0,
) -> tuple[Path, Path]:
    """Write ASS (styled inside the bottom 120 px strip of 1920x1080) and SRT files."""
    ass_path.parent.mkdir(parents=True, exist_ok=True)
    srt_path.parent.mkdir(parents=True, exist_ok=True)

    ass_lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1920",
        "PlayResY: 1080",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Default,Microsoft JhengHei,42,&H00FFFFFF,&H000000FF,&H000B1220,&H900B1220,-1,0,0,0,100,100,1,0,1,2,0,2,80,80,26,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    srt_blocks: list[str] = []
    idx = 1
    for cue in cues:
        text = str(cue.get("text") or "").strip()
        if not text:
            continue
        start = max(0.0, float(cue["start_s"]) + time_offset_s)
        end = max(start + 0.15, float(cue["end_s"]) + time_offset_s)
        ass_lines.append(
            f"Dialogue: 0,{_fmt_ass_time(start)},{_fmt_ass_time(end)},Default,,0,0,0,,{_esc_ass_text(text)}"
        )
        srt_blocks.append(
            f"{idx}\n{_fmt_srt_time(start)} --> {_fmt_srt_time(end)}\n{text}\n"
        )
        idx += 1

    ass_path.write_text("\n".join(ass_lines) + "\n", encoding="utf-8")
    srt_path.write_text("\n".join(srt_blocks), encoding="utf-8")
    return ass_path, srt_path


def merge_srts(scene_srts: list[tuple[Path, float]], out_srt: Path) -> Path:
    """Merge per-scene SRT files shifted by each scene's start offset in the final video."""
    out_srt.parent.mkdir(parents=True, exist_ok=True)
    blocks: list[str] = []
    idx = 1

    def _parse_ts(ts: str) -> float:
        hms, ms = ts.strip().split(",")
        h, m, s = [int(x) for x in hms.split(":")]
        return h * 3600 + m * 60 + s + int(ms) / 1000.0

    for srt_path, offset_s in scene_srts:
        if not srt_path.is_file():
            continue
        raw = srt_path.read_text(encoding="utf-8").strip()
        if not raw:
            continue
        for chunk in raw.split("\n\n"):
            lines = [ln for ln in chunk.splitlines() if ln.strip()]
            if len(lines) < 3 or "-->" not in lines[1]:
                continue
            a_s, b_s = [p.strip() for p in lines[1].split("-->")]
            na = _parse_ts(a_s) + offset_s
            nb = _parse_ts(b_s) + offset_s
            body = "\n".join(lines[2:])
            blocks.append(f"{idx}\n{_fmt_srt_time(na)} --> {_fmt_srt_time(nb)}\n{body}\n")
            idx += 1

    out_srt.write_text("\n".join(blocks), encoding="utf-8")
    return out_srt
