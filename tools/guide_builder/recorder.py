"""Scene-by-scene browser recorder and demo variant pre-warmer for PianoStudio."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
import json
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from tools.guide_builder import (
    BUILDER_ROOT,
    PRIMARY_DEMO_SONG,
    REPO_ROOT,
    REQUIRED_DEMO_VARIANTS,
)
from tools.guide_builder.tts_engine import CueAudio

MAIN_VENV_PYTHON = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
OVERLAY_JS_PATH = BUILDER_ROOT / "overlay.js"
CAPTURE_WIDTH = 1920
CAPTURE_HEIGHT = 960
VALID_AUDIO_EVENT_KINDS = frozenset(
    {"play", "pause", "stop", "preset", "gain", "speed", "seek", "source_change"}
)


def parse_variant_key(key: str) -> tuple[str, str, bool]:
    parts = key.split("__")
    if len(parts) != 3 or parts[2] not in {"f0", "f1"}:
        raise ValueError(f"Invalid variant key: {key!r}")
    return parts[0], parts[1], parts[2] == "f1"


def find_missing_variants(
    song_id: str,
    required: tuple[str, ...],
    results_root: Path,
) -> list[str]:
    base = results_root / "v2-variants" / song_id
    missing: list[str] = []
    for key in required:
        vdir = base / key
        xml_path = vdir / f"{song_id}.piano.musicxml"
        if not xml_path.is_file():
            missing.append(key)
    return missing


def ensure_demo_variants(results_root: Path = REPO_ROOT / "results") -> list[str]:
    """Generate any missing required demo variants for PRIMARY_DEMO_SONG."""
    missing = find_missing_variants(PRIMARY_DEMO_SONG, REQUIRED_DEMO_VARIANTS, results_root)
    generated: list[str] = []
    for key in missing:
        profile, key_mode, fingering = parse_variant_key(key)
        cmd = [
            str(MAIN_VENV_PYTHON),
            "-m",
            "pianosheet.simplify",
            "--song-id",
            PRIMARY_DEMO_SONG,
            "--profile",
            profile,
            "--key-mode",
            key_mode,
            "--fingering" if fingering else "--no-fingering",
            "--results-root",
            str(results_root),
        ]
        res = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(
                f"Failed to prewarm variant {key} ({res.returncode}):\n{res.stderr.strip()}"
            )
        generated.append(key)
    return generated


def wait_for_server(url: str, timeout_s: float = 20.0) -> None:
    deadline = time.monotonic() + timeout_s
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                if resp.status < 500:
                    return
        except Exception as exc:
            last_err = exc
            time.sleep(0.25)
    raise RuntimeError(f"PianoStudio UI server did not start at {url}: {last_err}")


def start_local_ui_server(port: int = 7891) -> subprocess.Popen[str]:
    cmd = [
        str(MAIN_VENV_PYTHON),
        "-m",
        "pianosheet.ui",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--no-browser",
    ]
    proc = subprocess.Popen(
        cmd,
        cwd=str(REPO_ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        wait_for_server(f"http://127.0.0.1:{port}/api/songs", timeout_s=20.0)
    except Exception:
        stop_local_ui_server(proc)
        raise
    return proc


def stop_local_ui_server(proc: subprocess.Popen[str] | None) -> None:
    if proc is None:
        return
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5.0)


@dataclass
class SceneTimeline:
    scene_id: str
    cues: list[dict[str, Any]] = field(default_factory=list)
    audio_events: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def add_cue(
        self,
        cue_id: str,
        text: str,
        start_s: float,
        end_s: float,
        wav_path: Path | None,
        is_demo: bool = False,
    ) -> None:
        self.cues.append(
            {
                "cue_id": cue_id,
                "text": text,
                "start_s": round(float(start_s), 4),
                "end_s": round(float(end_s), 4),
                "wav_path": str(wav_path) if wav_path is not None else None,
                "is_demo": bool(is_demo),
            }
        )

    def log_audio_event(self, kind: str, t: float, **payload: Any) -> None:
        if kind not in VALID_AUDIO_EVENT_KINDS:
            raise ValueError(f"Unsupported audio event kind: {kind!r}")
        ev: dict[str, Any] = {"kind": kind, "t": round(float(t), 4)}
        ev.update(payload)
        self.audio_events.append(ev)

    def to_dict(self) -> dict[str, Any]:
        return {
            "scene_id": self.scene_id,
            "cues": self.cues,
            "audio_events": self.audio_events,
            "metadata": self.metadata,
        }


class SceneContext:
    """High-level helper passed to each scene script during Playwright recording."""

    def __init__(self, page: Any, timeline: SceneTimeline, cues: dict[str, CueAudio]) -> None:
        self.page = page
        self.timeline = timeline
        self.cues = cues
        self._t0 = time.monotonic()

    def reset_clock(self) -> None:
        self._t0 = time.monotonic()

    def now(self) -> float:
        return max(0.0, time.monotonic() - self._t0)

    def inject_overlay(self) -> None:
        self.page.add_script_tag(content=OVERLAY_JS_PATH.read_text(encoding="utf-8"))

    def flash_sync_marker(self) -> None:
        self.page.evaluate("() => window.__psGuideOverlay?.setFlash(true)")
        self.page.wait_for_timeout(120)
        self.page.evaluate("() => window.__psGuideOverlay?.setFlash(false)")
        self.reset_clock()
        self.page.wait_for_timeout(100)

    def set_chapter_badge(self, text: str) -> None:
        self.page.evaluate("(t) => window.__psGuideOverlay?.setChapter(t)", text)

    def set_mode_badge(self, text: str) -> None:
        self.page.evaluate("(t) => window.__psGuideOverlay?.setMode(t)", text)

    def clear_highlight(self) -> None:
        self.page.evaluate("() => window.__psGuideOverlay?.clearHighlight()")

    def highlight(self, selector: str, label: str | None = None) -> None:
        box = self.page.locator(selector).first.bounding_box()
        if not box:
            return
        self.page.evaluate(
            "([rect, text]) => window.__psGuideOverlay?.highlightRect(rect, text)",
            [box, label or ""],
        )

    def move_and_click(
        self,
        selector: str,
        label: str | None = None,
        settle_ms: int = 380,
        clear_after: bool = True,
    ) -> None:
        loc = self.page.locator(selector).first
        loc.scroll_into_view_if_needed(timeout=5000)
        box = loc.bounding_box()
        if box:
            cx = box["x"] + box["width"] / 2.0
            cy = box["y"] + box["height"] / 2.0
            if label:
                self.page.evaluate(
                    "([rect, text]) => window.__psGuideOverlay?.highlightRect(rect, text)",
                    [box, label],
                )
            self.page.evaluate("([x, y]) => window.__psGuideOverlay?.moveCursor(x, y)", [cx, cy])
            self.page.wait_for_timeout(settle_ms)
            self.page.evaluate("([x, y]) => window.__psGuideOverlay?.ripple(x, y)", [cx, cy])
        loc.click()
        self.page.wait_for_timeout(180)
        if clear_after:
            self.clear_highlight()

    def log_audio_event(self, kind: str, **payload: Any) -> None:
        self.timeline.log_audio_event(kind, t=self.now(), **payload)

    def seek_to_seconds(self, target_s: float) -> float:
        """Seek the real PianoStudio #transport-seek slider to target_s and return actual seconds."""
        def _parse_mmss(txt: str) -> float:
            parts = txt.strip().split(":")
            if len(parts) == 2:
                return int(parts[0]) * 60.0 + float(parts[1])
            return 0.0

        total_s = _parse_mmss(self.page.locator("#transport-total").inner_text())
        if total_s <= 0.0:
            return 0.0
        clamped = max(0.0, min(total_s - 0.5, float(target_s)))
        slider_val = int(round((clamped / total_s) * 1000.0))
        self.page.evaluate(
            """(val) => {
                const el = document.getElementById('transport-seek');
                if (!el) return;
                el.value = String(val);
                el.dispatchEvent(new Event('change', { bubbles: true }));
            }""",
            slider_val,
        )
        self.page.wait_for_timeout(260)
        return round((slider_val / 1000.0) * total_s, 3)

    def wait_cue(self, cue_id: str, extra_s: float = 0.0) -> None:
        cue = self.cues[cue_id]
        start = self.now()
        end = start + cue.duration_s
        self.timeline.add_cue(
            cue_id=cue.cue_id,
            text=cue.text,
            start_s=start,
            end_s=end,
            wav_path=cue.wav_path,
            is_demo=cue.is_demo,
        )
        wait_s = cue.duration_s + cue.pause_after_s + extra_s
        if wait_s > 0:
            self.page.wait_for_timeout(int(wait_s * 1000))

    def wait_demo(self, duration_s: float, cue_id: str = "demo", text: str = "") -> None:
        start = self.now()
        self.timeline.add_cue(
            cue_id=cue_id,
            text=text,
            start_s=start,
            end_s=start + duration_s,
            wav_path=None,
            is_demo=True,
        )
        self.page.wait_for_timeout(int(duration_s * 1000))


def _screencast_frames_to_mp4(
    frames: list[tuple[float, bytes]],
    out_mp4: Path,
    fps: int = 24,
    end_ts: float | None = None,
) -> Path:
    if not frames:
        raise RuntimeError("No screencast frames captured.")
    frames_dir = out_mp4.parent / "_sc_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    for old in frames_dir.glob("*.jpg"):
        old.unlink()
    list_lines: list[str] = []
    for idx, (ts, raw) in enumerate(frames):
        fpath = frames_dir / f"f_{idx:05d}.jpg"
        fpath.write_bytes(raw)
        if idx + 1 < len(frames):
            dur = max(1.0 / 60.0, frames[idx + 1][0] - ts)
        elif end_ts is not None:
            dur = max(1.0 / fps, end_ts - ts)
        else:
            dur = 1.0 / fps
        list_lines.append(f"file '{fpath.as_posix()}'")
        list_lines.append(f"duration {dur:.6f}")
    list_lines.append(f"file '{(frames_dir / f'f_{len(frames)-1:05d}.jpg').as_posix()}'")
    concat_file = frames_dir / "list.txt"
    concat_file.write_text("\n".join(list_lines) + "\n", encoding="utf-8")
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_file),
        "-vf",
        f"scale={CAPTURE_WIDTH}:{CAPTURE_HEIGHT}:flags=lanczos,fps={fps}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "18",
        str(out_mp4),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg screencast encode failed: {res.stderr.strip()}")
    return out_mp4


def record_scene(
    scene_id: str,
    fn: Callable[[SceneContext], None],
    cues: list[CueAudio],
    base_url: str,
    out_dir: Path,
    capture_backend: str = "screencast",
    headless: bool = False,
) -> Path:
    """Record a single scene in a clean 1920x960 Edge context; returns scene_timeline.json path."""
    from playwright.sync_api import sync_playwright

    scene_dir = Path(out_dir) / scene_id
    scene_dir.mkdir(parents=True, exist_ok=True)
    cue_map = {c.cue_id: c for c in cues}
    timeline = SceneTimeline(scene_id=scene_id, metadata={"capture_backend": capture_backend})

    raw_video_path: Path | None = None
    sc_frames: list[tuple[float, bytes]] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(
            channel="msedge",
            headless=headless,
            args=[
                "--autoplay-policy=no-user-gesture-required",
                "--disable-features=AudioServiceOutOfProcess",
            ],
        )
        ctx_kwargs: dict[str, Any] = {
            "viewport": {"width": CAPTURE_WIDTH, "height": CAPTURE_HEIGHT},
            "device_scale_factor": 1,
        }
        if capture_backend == "video":
            ctx_kwargs["record_video_dir"] = str(scene_dir)
            ctx_kwargs["record_video_size"] = {"width": CAPTURE_WIDTH, "height": CAPTURE_HEIGHT}

        context = browser.new_context(**ctx_kwargs)
        page = context.new_page()
        cdp = None
        if capture_backend == "screencast":
            cdp = context.new_cdp_session(page)

            def _on_frame(event: dict[str, Any]) -> None:
                sc_frames.append((time.monotonic(), base64.b64decode(event["data"])))
                cdp.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})

            cdp.on("Page.screencastFrame", _on_frame)
            cdp.send(
                "Page.startScreencast",
                {
                    "format": "jpeg",
                    "quality": 92,
                    "maxWidth": CAPTURE_WIDTH,
                    "maxHeight": CAPTURE_HEIGHT,
                    "everyNthFrame": 1,
                },
            )

        page.goto(base_url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_selector("#toggle-library-btn", timeout=20000)
        page.wait_for_timeout(800)
        sc = SceneContext(page, timeline, cue_map)
        sc.inject_overlay()
        sc.flash_sync_marker()
        fn(sc)
        timeline.metadata["duration_s"] = round(sc.now(), 4)
        page.wait_for_timeout(200)
        sc_end_ts = time.monotonic()

        if cdp is not None:
            cdp.send("Page.stopScreencast")

        if capture_backend == "video" and page.video is not None:
            raw_video_path = Path(page.video.path())

        context.close()
        browser.close()

    if capture_backend == "screencast":
        raw_mp4 = scene_dir / "raw.mp4"
        _screencast_frames_to_mp4(sc_frames, raw_mp4, fps=24, end_ts=sc_end_ts)
        timeline.metadata["raw_video"] = str(raw_mp4)
    elif raw_video_path is not None:
        target = scene_dir / f"raw{raw_video_path.suffix}"
        if raw_video_path.resolve() != target.resolve():
            raw_video_path.replace(target)
        timeline.metadata["raw_video"] = str(target)

    tl_path = scene_dir / "scene_timeline.json"
    tl_path.write_text(json.dumps(timeline.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return tl_path
