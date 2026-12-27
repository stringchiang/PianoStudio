"""Unified CLI for PianoStudio user guide & automated tutorial video builder."""

from __future__ import annotations

import argparse
from pathlib import Path

from tools.guide_builder import BUILD_DIR, BUILDER_ROOT, GUIDE_ROOT, REPO_ROOT
from tools.guide_builder.audio_mixer import concat_scenes, mix_scene, render_title_card
from tools.guide_builder.manual_builder import build_manual
from tools.guide_builder.recorder import (
    ensure_demo_variants,
    record_scene,
    start_local_ui_server,
    stop_local_ui_server,
)
from tools.guide_builder.scenes_overview import OVERVIEW_SCENES
from tools.guide_builder.scenes_tutorial import TUTORIAL_SCENES
from tools.guide_builder.screenshots import capture_all_screenshots
from tools.guide_builder.tts_engine import VoiceEngine, generate_voice_preview


def _selected_videos(video_arg: str) -> list[tuple[str, str, list[dict]]]:
    items: list[tuple[str, str, list[dict]]] = []
    if video_arg in {"overview", "all"}:
        items.append(("overview", "01-feature-overview", OVERVIEW_SCENES))
    if video_arg in {"tutorial", "all"}:
        items.append(("tutorial", "02-step-by-step-tutorial", TUTORIAL_SCENES))
    return items


def _all_cues_for_scenes(scenes: list[dict], only_scene: str | None = None) -> list:
    cues = []
    for sc in scenes:
        if only_scene and sc["id"] != only_scene:
            continue
        cues.extend(sc["cues"])
    return cues


def _cmd_build_tts(args: argparse.Namespace) -> int:
    cache_dir = Path(args.cache_dir) if args.cache_dir else BUILD_DIR / "tts_cache"
    engine = VoiceEngine(engine=args.tts, cache_dir=cache_dir)
    for key, _, scenes in _selected_videos(args.video):
        cues = _all_cues_for_scenes(scenes, args.scene)
        print(f"[build-tts] {key}: synthesizing {len(cues)} cues via --tts {args.tts} ...")
        out = engine.synthesize_cues(cues)
        total = sum(c.duration_s for c in out)
        print(f"[build-tts] {key}: done ({total:.1f}s total narration)")
    return 0


def _cmd_capture(args: argparse.Namespace) -> int:
    cache_dir = Path(args.cache_dir) if args.cache_dir else BUILD_DIR / "tts_cache"
    engine = VoiceEngine(engine=args.tts, cache_dir=cache_dir)

    # Hard check: TTS cache MUST already exist before capture
    for key, _, scenes in _selected_videos(args.video):
        cues = _all_cues_for_scenes(scenes, args.scene)
        cached = engine.lookup_cached_cues(cues)
        missing = [c.cue_id for c in cues if not c.is_demo and c.text.strip() and c.cue_id not in cached]
        if missing:
            print(
                f"[ERROR] Missing TTS cache for {key} ({len(missing)} cues, e.g. {missing[0]}). "
                "Run 'build-tts' before 'capture'."
            )
            return 2

    proc = start_local_ui_server(port=args.port)
    base_url = f"http://127.0.0.1:{args.port}"
    try:
        for key, out_stem, scenes in _selected_videos(args.video):
            out_dir = BUILD_DIR / "scenes" / out_stem
            for sc in scenes:
                if args.scene and sc["id"] != args.scene:
                    continue
                cue_audios = engine.synthesize_cues(sc["cues"])
                print(f"[capture] {key}/{sc['id']} ...")
                tl_path = record_scene(
                    scene_id=sc["id"],
                    fn=sc["fn"],
                    cues=cue_audios,
                    base_url=base_url,
                    out_dir=out_dir,
                    capture_backend="screencast",
                    headless=False,
                )
                print(f"[capture] saved {tl_path}")
    finally:
        stop_local_ui_server(proc)
    return 0


def _cmd_mix(args: argparse.Namespace) -> int:
    results_root = REPO_ROOT / "results"
    GUIDE_ROOT.mkdir(parents=True, exist_ok=True)
    only_scene = getattr(args, "scene", None)
    for key, out_stem, scenes in _selected_videos(args.video):
        if only_scene:
            scenes = [sc for sc in scenes if sc["id"] == only_scene]
            if not scenes:
                continue
        scenes_root = BUILD_DIR / "scenes" / out_stem
        part_mp4s: list[Path] = []
        part_srts: list[Path | None] = []
        for idx, sc in enumerate(scenes, start=1):
            sdir = scenes_root / sc["id"]
            if not (sdir / "scene_timeline.json").is_file():
                print(f"[ERROR] Missing scene_timeline.json for {sc['id']}. Run 'capture' first.")
                return 2
            card_png = sdir / "title_card.png"
            card_mp4 = sdir / "title_card.mp4"
            card_dur = 2.6 if idx == 1 else 2.0
            eyebrow = "PianoStudio 重要功能介紹" if key == "overview" else "PianoStudio 新手教學"
            render_title_card(sc["title"], sc["subtitle"], card_png, card_dur, card_mp4, eyebrow=eyebrow)
            part_mp4s.append(card_mp4)
            part_srts.append(None)

            mixed_mp4 = sdir / "mixed.mp4"
            print(f"[mix] {key}/{sc['id']} ...")
            mix_scene(sdir, results_root, mixed_mp4)
            part_mp4s.append(mixed_mp4)
            part_srts.append(sdir / "sub.srt")

        if only_scene:
            continue

        out_mp4 = GUIDE_ROOT / f"{out_stem}.mp4"
        srt_dir = GUIDE_ROOT / "subtitles"
        srt_dir.mkdir(parents=True, exist_ok=True)
        out_srt = srt_dir / f"{out_stem}.srt"
        stale_srt = GUIDE_ROOT / f"{out_stem}.srt"
        if stale_srt.exists():
            stale_srt.unlink()
        print(f"[mix] concatenating -> {out_mp4}")
        concat_scenes(part_mp4s, out_mp4, out_srt, part_srts)
        print(f"[mix] done: {out_mp4} + {out_srt}")
    return 0


def _cmd_screenshots(args: argparse.Namespace) -> int:
    proc = start_local_ui_server(port=args.port)
    try:
        shots_dir = GUIDE_ROOT / "screenshots"
        shots = capture_all_screenshots(f"http://127.0.0.1:{args.port}", shots_dir)
        print(f"[screenshots] captured {len(shots)} images in {shots_dir}")
    finally:
        stop_local_ui_server(proc)
    return 0


def _cmd_manual(args: argparse.Namespace) -> int:
    shots_dir = GUIDE_ROOT / "screenshots"
    outputs = build_manual(BUILDER_ROOT / "manual_content.yaml", shots_dir, GUIDE_ROOT)
    for k, p in outputs.items():
        print(f"[manual] {k}: {p} ({p.stat().st_size} bytes)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PianoStudio user guide & tutorial video builder")
    sub = parser.add_subparsers(dest="command", required=True)

    p_prev = sub.add_parser("preview-voice", help="Generate voice_preview.wav from voice_sample/")
    p_prev.add_argument("--text", default=None)

    sub.add_parser("prewarm", help="Ensure all 8 demo variants exist for taeyang-nun-ko-ib")

    for name in ("build-tts", "capture", "mix", "all"):
        sp = sub.add_parser(name)
        sp.add_argument("--tts", choices=("clone", "edge"), default="edge")
        sp.add_argument("--video", choices=("overview", "tutorial", "all"), default="all")
        sp.add_argument("--scene", default=None)
        sp.add_argument("--port", type=int, default=7891)
        sp.add_argument("--cache-dir", default=None)

    p_shots = sub.add_parser("screenshots")
    p_shots.add_argument("--port", type=int, default=7891)

    sub.add_parser("manual")

    args = parser.parse_args(argv)

    if args.command == "preview-voice":
        c = generate_voice_preview(text=args.text)
        print(f"[preview-voice] {c.wav_path} ({c.duration_s:.2f}s)")
        return 0
    if args.command == "prewarm":
        made = ensure_demo_variants()
        print(f"[prewarm] generated {len(made)} variant(s): {made}")
        return 0
    if args.command == "build-tts":
        return _cmd_build_tts(args)
    if args.command == "capture":
        return _cmd_capture(args)
    if args.command == "mix":
        return _cmd_mix(args)
    if args.command == "screenshots":
        return _cmd_screenshots(args)
    if args.command == "manual":
        return _cmd_manual(args)
    if args.command == "all":
        made = ensure_demo_variants()
        print(f"[all] prewarm generated {len(made)} variant(s)")
        for fn in (_cmd_build_tts, _cmd_capture, _cmd_mix, _cmd_screenshots, _cmd_manual):
            rc = fn(args)
            if rc != 0:
                return rc
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
