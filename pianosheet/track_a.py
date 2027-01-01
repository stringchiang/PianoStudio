"""Track A CLI: Faithful Original Piano Transcription (RoFormer + Transkun V2 + DP Hand Split).

Usage:
    python -m pianosheet.track_a --batch-default --out-dir results\\v2-track-a
    python -m pianosheet.track_a --audio audio\\song.mp3 --sep-mode piano --out-dir results\\v2-track-a
    python -m pianosheet.track_a --self-test
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from pianosheet.arrange import check_playability
from pianosheet.audio_render import build_sync_map, render_compare_wav, render_pdf, render_wav
from pianosheet.common import REPO_ROOT, PianoSheetError, SongBlueprint, safe_song_dir
from pianosheet.engrave import (
    build_piano_solo_score,
    build_synced_playback_score,
    export_musicxml_and_midi,
    verify_roundtrip,
)
from pianosheet.engrave_markup import (
    derive_velocity_dynamics,
    inject_pedal_cc64_midi,
    inject_pedal_directions_xml,
    normalize_pedal_events,
    verify_route_b_xml_integrity,
)
from pianosheet.hand_split import split_hands_dp
from pianosheet.piano_denoise import denoise_piano_notes
from pianosheet.piano_quantize import (
    build_measures_for_track_a,
    estimate_key_from_notes,
    quantize_piano_notes,
)
from pianosheet.piano_sep import separate_piano
from pianosheet.transkun_adapter import load_transkun_notes, run_transkun

TRACK_A_ALGO_VERSION = 2

DEFAULT_BENCHMARKS: list[dict] = [
    {
        "song_id": "kevin_macleod-heartbreaking",
        "title": "Heartbreaking (Kevin MacLeod)",
        "audio": "audio/kevin_macleod-heartbreaking.mp3",
        "sep_mode": "none",
        "ss2_dir": None,
        "stage0_json": "results/kevin_macleod-heartbreaking.json",
    },
    {
        "song_id": "beethoven-sonata-28-op101-mvt1",
        "title": "Beethoven Sonata No. 28 Op. 101 Mvt. 1",
        "audio": "audio/beethoven-sonata-28-op101-mvt1.ogg",
        "sep_mode": "none",
        "ss2_dir": None,
        "stage0_json": "results/beethoven-sonata-28-op101-mvt1.json",
    },
    {
        "song_id": "adele-someone-like-you",
        "title": "Someone Like You (Adele) — Piano",
        "audio": "audio/adele-someone-like-you.mp3",
        "sep_mode": "piano",
        "ss2_dir": "results/stage3-v1-ab/adele-someone-like-you/ss2",
        "stage0_json": None,
    },
    {
        "song_id": "rihanna-stay",
        "title": "Stay (Rihanna) — Piano",
        "audio": "audio/rihanna-stay.mp3",
        "sep_mode": "piano",
        "ss2_dir": "results/stage3-v1-ab/rihanna-stay/ss2",
        "stage0_json": None,
    },
]


def _pretty_title(song_id: str) -> str:
    return song_id.replace("_", " ").replace("-", " ").title()


def _render_proofread(report: dict) -> str:
    sep = report["separation"]
    tk = report["transkun"]
    qt = report["quantize"]
    sp = report["hand_split"]
    lines = [
        f"# proofread.md — {report['title']} (Track A algo v{report['algo_version']})",
        "",
        "## 1. Summary",
        f"- song_id: `{report['song_id']}`",
        f"- algo_version: `{report['algo_version']}`",
        f"- grid_source: `{report['grid_source']}`",
        f"- key: `{report['key']}`"
        + (f" (K-S margin {report['key_margin']})" if report.get("key_margin") is not None else ""),
        f"- meter: `{report['meter']}` | BPM: `{report['bpm']}` | measures: `{report['n_measures']}`",
        f"- separation: mode=`{sep.get('mode')}`, model=`{sep.get('model')}`, rms_ratio=`{sep.get('rms_ratio')}`",
    ]
    for w in sep.get("warnings", []):
        lines.append(f"  - WARNING: {w}")
    lines.extend([
        f"- denoise: `{report['denoise']}`",
        f"- transkun: raw=`{tk.get('raw_notes')}`, kept=`{tk.get('kept_notes')}` "
        f"(dropped vel={tk.get('dropped_velocity')}, dur={tk.get('dropped_duration')}, rng={tk.get('dropped_range')}); "
        f"pedal CC64 events=`{tk.get('n_pedal_events')}`, down_ratio=`{tk.get('pedal_down_ratio')}`",
        f"- quantize: in=`{qt.get('input_notes')}`, out=`{qt.get('output_notes')}`, "
        f"deduped=`{qt.get('deduped')}`, dropped_poly=`{qt.get('dropped_polyphony')}`, "
        f"truncated=`{qt.get('truncated_same_pitch')}`, rolled_chords=`{qt.get('rolled_chords')}`, "
        f"triplet_beats=`{qt.get('triplet_beats')}`",
        f"- hand_split: LH=`{sp.get('lh_notes')}`, RH=`{sp.get('rh_notes')}`, "
        f"dropped_guard=`{sp.get('dropped_guard')}`, trimmed_cross=`{sp.get('trimmed_cross')}`, "
        f"pedal_ext=`{sp.get('pedal_extended', 0)}`, v2_notes=`{sp.get('voice2_notes', 0)}`, "
        f"barline_cap=`{sp.get('barline_capped', 0)}`",
        f"- pedal_events: `{len(report['pedal_events'])}`",
        f"- dynamics_events: `{len(report['dynamics_events'])}`",
        "",
        "## 2. Quality Gates",
        f"- playability_violations: **{len(report['violations'])}**",
    ])
    for v in report["violations"][:10]:
        lines.append(f"  - {v['kind']} @slot {v['slot']}: {v['detail']}")
    rt = report["roundtrip"]["piano"]
    lines.extend([
        f"- piano round-trip: `{'PASS' if rt['ok'] else 'FAIL'}` "
        f"(xml {rt['musicxml']['n_got']}/{rt['musicxml']['n_want']}, "
        f"midi {rt['midi']['n_got']}/{rt['midi']['n_want']})",
        f"- XML integrity: `{'PASS' if report['xml_integrity']['ok'] else 'FAIL'}`",
        "",
        "## 3. PDF & Audible WAV Audit",
    ])
    pdf_info = report["outputs"].get("piano_pdf", {})
    if pdf_info.get("ok"):
        lines.append(f"- piano_pdf: `PASS` ({pdf_info.get('pages')} pages, {pdf_info.get('size_bytes')} B)")
    else:
        lines.append(f"- piano_pdf: `{pdf_info.get('skipped') or pdf_info.get('error') or 'FAIL'}`")
    pw = report["outputs"].get("piano_wav", {})
    if pw.get("ok"):
        lines.append(f"- piano_wav: `PASS` ({pw.get('duration_s')}s, rms={pw.get('rms')}, {pw.get('size_bytes')} B)")
    else:
        lines.append(f"- piano_wav: `{pw.get('skipped') or pw.get('error') or 'FAIL'}`")
    cw = report["outputs"].get("compare_wav", {})
    if cw.get("ok"):
        lines.append(
            f"- compare_wav (L=Original, R=Transcribed Piano): `PASS` "
            f"({cw.get('duration_s')}s, shift={cw.get('shift_s')}s, "
            f"L_rms={cw.get('orig_rms')}, R_rms={cw.get('piano_rms')}, {cw.get('size_bytes')} B)"
        )
    else:
        lines.append(f"- compare_wav: `{cw.get('skipped') or cw.get('error') or 'FAIL'}`")
    lines.append("")
    return "\n".join(lines)


def build_track_a_from_notes(
    bp: SongBlueprint,
    raw_notes: list[dict],
    out_dir: Path,
    sep_info: dict,
    transkun_stats: dict,
    grid_source: str,
    key_margin: float | None = None,
    no_pdf: bool = False,
    no_wav: bool = False,
) -> dict:
    """Denoize, quantize, DP hand-split, engrave, and audit the Grand Staff output."""
    song_out = safe_song_dir(out_dir, bp.song_id)
    song_out.mkdir(parents=True, exist_ok=True)

    denoised_notes, denoise_stats = denoise_piano_notes(
        raw_notes,
        bp.measures,
        bp.key_tonic,
        bp.key_mode,
        chords=bp.chords,
        sep_mode=sep_info.get("mode", "piano"),
    )
    if (
        grid_source != "sheetsage2"
        and denoise_stats["dropped_total"] > 0
        and denoised_notes
    ):
        tonic, mode, new_margin = estimate_key_from_notes(denoised_notes)
        bp.key_tonic = tonic
        bp.key_mode = mode
        key_margin = new_margin

    q_notes, quant_stats = quantize_piano_notes(
        denoised_notes,
        bp.measures,
        enable_rolled_chords=True,
        enable_local_triplets=True,
    )
    pedal_events = normalize_pedal_events(
        transkun_stats.get("pedal_intervals", []), bp.measures
    )
    hand_notes, split_stats = split_hands_dp(
        q_notes,
        bp.key_tonic,
        bp.key_mode,
        measures=bp.measures,
        enable_sustained_memory=True,
        enable_pedal_bridge=(len(pedal_events) == 0),
    )
    violations = check_playability(hand_notes, max_lh_notes=5)
    vel_dyns = None if bp.sections else derive_velocity_dynamics(hand_notes, bp.measures)

    score, logical = build_piano_solo_score(
        bp,
        hand_notes,
        emit_section_dynamics=bool(bp.sections),
        velocity_dynamics=vel_dyns,
    )
    xml_path = song_out / f"{bp.song_id}.piano.musicxml"
    mid_path = song_out / f"{bp.song_id}.piano.mid"
    pdf_path = song_out / f"{bp.song_id}.piano.pdf"
    export_musicxml_and_midi(score, xml_path, mid_path)

    if pedal_events:
        inject_pedal_directions_xml(xml_path, pedal_events)
        inject_pedal_cc64_midi(mid_path, pedal_events, bp.measures)

    rt = verify_roundtrip(xml_path, mid_path, logical, bp.bpm, measures=bp.measures)
    xml_integrity = verify_route_b_xml_integrity(
        xml_path,
        expect_pedal=bool(pedal_events),
        expect_dynamics=bool(bp.sections or vel_dyns),
        expect_tuplet=(quant_stats.get("triplet_beats", 0) > 0),
        expect_arpeggiate=any(n.arpeggiate for n in hand_notes),
    )

    outputs: dict[str, dict] = {}
    outputs["piano_pdf"] = {"skipped": "--no-pdf"} if no_pdf else render_pdf(xml_path, pdf_path)

    if no_wav:
        outputs["piano_wav"] = {"skipped": "--no-wav"}
        outputs["compare_wav"] = {"skipped": "--no-wav"}
    else:
        piano_wav = song_out / f"{bp.song_id}.piano.wav"
        outputs["piano_wav"] = render_wav(xml_path, piano_wav)

        if bp.audio_path is not None and bp.audio_path.is_file() and bp.measures:
            synced_score = build_synced_playback_score(score, bp.measures, strip_vocal=False)
            compare_wav = song_out / f"{bp.song_id}.compare.wav"
            with tempfile.TemporaryDirectory() as td:
                synced_xml = Path(td) / "synced.musicxml"
                synced_score.write("musicxml", fp=str(synced_xml))
                outputs["compare_wav"] = render_compare_wav(
                    synced_xml, bp.audio_path, compare_wav, bp.measures[0]
                )
        else:
            outputs["compare_wav"] = {"skipped": "no original audio file"}

    report = {
        "song_id": bp.song_id,
        "title": bp.title,
        "audio_path": str(bp.audio_path) if bp.audio_path else None,
        "algo_version": TRACK_A_ALGO_VERSION,
        "grid_source": grid_source,
        "key": f"{bp.key_tonic} {bp.key_mode}",
        "key_margin": key_margin,
        "meter": f"{bp.meter_num}/{bp.meter_den}",
        "bpm": round(bp.bpm),
        "bpm_raw": bp.bpm,
        "n_measures": len(bp.measures),
        "separation": sep_info,
        "transkun": transkun_stats,
        "denoise": denoise_stats,
        "quantize": quant_stats,
        "hand_split": split_stats,
        "pedal_events": pedal_events,
        "dynamics_events": vel_dyns if vel_dyns is not None else [],
        "xml_integrity": xml_integrity,
        "violations": violations,
        "roundtrip": {"piano": rt},
        "outputs": outputs,
    }
    (song_out / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    shift_s = float(outputs.get("compare_wav", {}).get("shift_s", 0.0) or 0.0)
    (song_out / "sync_map.json").write_text(
        json.dumps(build_sync_map(bp.measures, bp.bpm, shift_s), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (song_out / "proofread.md").write_text(_render_proofread(report), encoding="utf-8")
    return report


def process_song(
    song_id: str,
    title: str | None,
    audio_path: Path,
    sep_mode: str,
    ss2_dir: Path | None,
    stage0_json: Path | None,
    out_dir: Path,
    min_velocity: int | None,
    device: str,
    no_pdf: bool,
    no_wav: bool,
    force: bool,
) -> dict:
    song_out = safe_song_dir(out_dir, song_id)
    song_out.mkdir(parents=True, exist_ok=True)

    sep_info = separate_piano(audio_path, song_out, sep_mode=sep_mode, force=force)
    raw_mid = song_out / "raw_transkun.mid"
    run_transkun(Path(sep_info["piano_path"]), raw_mid, device=device, force=force)
    eff_min_vel = 8 if min_velocity is None else min_velocity
    eff_min_dur = 0.025 if min_velocity is None else 0.045
    raw_notes, tk_stats = load_transkun_notes(
        raw_mid, min_velocity=eff_min_vel, min_dur_s=eff_min_dur
    )

    measures, bpm, m_num, m_den, tonic, mode, key_margin, sections, chords, grid_source = (
        build_measures_for_track_a(
            song_id=song_id,
            audio_path=audio_path,
            raw_notes=raw_notes,
            ss2_dir=ss2_dir,
            stage0_json=stage0_json,
            enable_compound_6_8=True,
        )
    )
    bp = SongBlueprint(
        song_id=song_id,
        title=title or _pretty_title(song_id),
        audio_path=audio_path,
        bpm=bpm,
        meter_num=m_num,
        meter_den=m_den,
        key_tonic=tonic,
        key_mode=mode,
        measures=measures,
        vocal_notes=[],
        ins_notes=[],
        chords=chords,
        sections=sections,
        metadata={"source": "track_a", "grid_source": grid_source},
    )
    return build_track_a_from_notes(
        bp=bp,
        raw_notes=raw_notes,
        out_dir=out_dir,
        sep_info=sep_info,
        transkun_stats=tk_stats,
        grid_source=grid_source,
        key_margin=key_margin,
        no_pdf=no_pdf,
        no_wav=no_wav,
    )


def _status_ok(val: dict) -> bool:
    return bool(val.get("ok") or (val.get("skipped") and not val.get("missing_dependency")))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="PianoSheet v2 Track A (RoFormer -> Transkun V2 -> DP Hand Split -> Grand Staff + WAV Audit)"
    )
    parser.add_argument("--batch-default", action="store_true", help="Run the 4 benchmark songs")
    parser.add_argument("--only", default=None, help="Comma-separated song_ids (with --batch-default)")
    parser.add_argument("--audio", type=Path, default=None, help="Single song audio path")
    parser.add_argument("--song-id", default=None)
    parser.add_argument("--title", default=None)
    parser.add_argument("--sep-mode", choices=["none", "piano", "instrumental"], default="piano")
    parser.add_argument("--ss2-dir", type=Path, default=None)
    parser.add_argument("--stage0-json", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "results" / "v2-track-a")
    parser.add_argument("--min-velocity", type=int, default=None)
    parser.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    parser.add_argument("--no-pdf", action="store_true")
    parser.add_argument("--no-wav", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)

    if args.self_test:
        from pianosheet.selftest_a import run_self_test

        return run_self_test()

    jobs: list[dict] = []
    if args.batch_default:
        only = {x.strip() for x in args.only.split(",") if x.strip()} if args.only else None
        for cfg in DEFAULT_BENCHMARKS:
            if only and cfg["song_id"] not in only:
                continue
            jobs.append({
                "song_id": cfg["song_id"],
                "title": cfg["title"],
                "audio": REPO_ROOT / cfg["audio"],
                "sep_mode": cfg["sep_mode"],
                "ss2_dir": (REPO_ROOT / cfg["ss2_dir"]) if cfg["ss2_dir"] else None,
                "stage0_json": (REPO_ROOT / cfg["stage0_json"]) if cfg["stage0_json"] else None,
            })
    elif args.audio is not None:
        jobs.append({
            "song_id": args.song_id or args.audio.stem,
            "title": args.title,
            "audio": args.audio,
            "sep_mode": args.sep_mode,
            "ss2_dir": args.ss2_dir,
            "stage0_json": args.stage0_json,
        })
    else:
        print("Error: specify --batch-default, --audio, or --self-test", file=sys.stderr)
        return 2

    failures: list[str] = []
    for i, job in enumerate(jobs, 1):
        sid = job["song_id"]
        print(f"[{i}/{len(jobs)}] {sid} (sep={job['sep_mode']}) ...", flush=True)
        try:
            rep = process_song(
                song_id=sid,
                title=job["title"],
                audio_path=job["audio"],
                sep_mode=job["sep_mode"],
                ss2_dir=job["ss2_dir"],
                stage0_json=job["stage0_json"],
                out_dir=args.out_dir,
                min_velocity=args.min_velocity,
                device=args.device,
                no_pdf=args.no_pdf,
                no_wav=args.no_wav,
                force=args.force,
            )
            ok = (
                len(rep["violations"]) == 0
                and rep["roundtrip"]["piano"]["ok"]
                and rep["xml_integrity"]["ok"]
                and all(_status_ok(v) for v in rep["outputs"].values())
            )
            print(
                f"  grid={rep['grid_source']} key={rep['key']} bpm={rep['bpm']} meter={rep['meter']} "
                f"notes={rep['hand_split']['lh_notes']}LH/{rep['hand_split']['rh_notes']}RH "
                f"rms_ratio={rep['separation'].get('rms_ratio')} viol={len(rep['violations'])} "
                f"rt={rep['roundtrip']['piano']['ok']} "
                f"pdf={rep['outputs']['piano_pdf'].get('pages', rep['outputs']['piano_pdf'].get('skipped'))}p "
                f"cmp={rep['outputs']['compare_wav'].get('duration_s', rep['outputs']['compare_wav'].get('skipped'))}s"
            )
            if not ok:
                failures.append(f"{sid}: gate check failed")
        except (PianoSheetError, OSError, json.JSONDecodeError) as exc:
            print(f"  FAILED: {exc}")
            failures.append(f"{sid}: {exc}")
        except Exception as exc:
            print(f"  FAILED: {type(exc).__name__}: {exc}")
            failures.append(f"{sid}: {type(exc).__name__}: {exc}")

    print(f"\nTrack A summary: {len(jobs) - len(failures)}/{len(jobs)} succeeded")
    if failures:
        for f in failures:
            print(f"  FAIL: {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
