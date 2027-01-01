"""Track B CLI: SheetSage2 backbone -> Lead Sheet + Structure-Aware Piano-Vocal + WAV Audit.

Usage:
    python -m pianosheet.track_b --batch-default --out-dir results\\v2-track-b
    python -m pianosheet.track_b --audio audio\\song.mp3 --ss2-dir path\\to\\ss2 --out-dir results\\v2-track-b
    python -m pianosheet.track_b --self-test
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from pianosheet.arrange import arrange_accompaniment, check_playability
from pianosheet.audio_render import build_sync_map, render_compare_wav, render_pdf, render_wav
from pianosheet.common import REPO_ROOT, PianoSheetError, SongBlueprint, safe_song_dir, validate_song_id
from pianosheet.engrave import (
    build_leadsheet_score,
    build_piano_vocal_score,
    build_synced_playback_score,
    export_musicxml_and_midi,
    verify_roundtrip,
)
from pianosheet.ss2_adapter import load_blueprint_from_ss2, run_sheetsage2

DEFAULT_BENCHMARKS: list[tuple[str, str, str, str]] = [
    (
        "adele-someone-like-you",
        "Someone Like You (Adele)",
        "audio/adele-someone-like-you.mp3",
        "results/stage3-v1-ab/adele-someone-like-you/ss2",
    ),
    (
        "rihanna-stay",
        "Stay (Rihanna)",
        "audio/rihanna-stay.mp3",
        "results/stage3-v1-ab/rihanna-stay/ss2",
    ),
    (
        "RWC_P041",
        "RWC Pop P041",
        "Datasets/rwc/RWC-P/RWC_P041.wav",
        "results/stage3-v1-ab/RWC_P041/ss2",
    ),
    (
        "RWC_P062",
        "RWC Pop P062",
        "Datasets/rwc/RWC-P/RWC_P062.wav",
        "results/stage3-v1-ab/RWC_P062/ss2",
    ),
    (
        "RWC_P079",
        "RWC Pop P079",
        "Datasets/rwc/RWC-P/RWC_P079.wav",
        "results/stage3-v1-ab/RWC_P079/ss2",
    ),
]


def _render_proofread(report: dict) -> str:
    lines = [
        f"# proofread.md — {report['title']} (Track B v2)",
        "",
        "## 1. Summary",
        f"- song_id: `{report['song_id']}`",
        f"- key: `{report['key']}`",
        f"- meter: `{report['meter']}` | BPM: `{report['bpm']}`",
        f"- measures: `{report['n_measures']}` | sections: `{', '.join(report['sections']) or 'none'}`",
        f"- vocal_octave_shift: `{report['vocal_octave_shift']:+d}` semitones",
        f"- chords: `{report['n_chords']}` (slash inversions: `{report['n_slash_chords']}`)",
        f"- notes: vocal `{report['n_vocal_notes']}`, intro/ins `{report['n_ins_notes']}`, accomp `{report['n_accomp_notes']}`",
        "",
        "## 2. Quality Gates",
        f"- playability_violations: **{len(report['violations'])}**",
    ]
    for v in report["violations"][:10]:
        lines.append(f"  - {v['kind']} @slot {v['slot']}: {v['detail']}")
    ls_rt = report["roundtrip"]["leadsheet"]
    pv_rt = report["roundtrip"]["piano"]
    lines.extend([
        f"- leadsheet round-trip: `{'PASS' if ls_rt['ok'] else 'FAIL'}` "
        f"(xml {ls_rt['musicxml']['n_got']}/{ls_rt['musicxml']['n_want']}, "
        f"midi {ls_rt['midi']['n_got']}/{ls_rt['midi']['n_want']})",
        f"- piano-vocal round-trip: `{'PASS' if pv_rt['ok'] else 'FAIL'}` "
        f"(xml {pv_rt['musicxml']['n_got']}/{pv_rt['musicxml']['n_want']}, "
        f"midi {pv_rt['midi']['n_got']}/{pv_rt['midi']['n_want']})",
        "",
        "## 3. PDF & Audible WAV Audit",
    ])
    for name in ("leadsheet_pdf", "piano_pdf"):
        info = report["outputs"].get(name, {})
        if info.get("ok"):
            lines.append(f"- {name}: `PASS` ({info.get('pages')} pages, {info.get('size_bytes')} B)")
        else:
            lines.append(f"- {name}: `{info.get('skipped') or info.get('error') or 'FAIL'}`")
    pw = report["outputs"].get("piano_wav", {})
    if pw.get("ok"):
        lines.append(f"- piano_wav: `PASS` ({pw.get('duration_s')}s, rms={pw.get('rms')}, {pw.get('size_bytes')} B)")
    else:
        lines.append(f"- piano_wav: `{pw.get('skipped') or pw.get('error') or 'FAIL'}`")
    cw = report["outputs"].get("compare_wav", {})
    if cw.get("ok"):
        lines.append(
            f"- compare_wav (L=Original, R=Piano-Vocal): `PASS` "
            f"({cw.get('duration_s')}s, shift={cw.get('shift_s')}s, "
            f"L_rms={cw.get('orig_rms')}, R_rms={cw.get('piano_rms')}, {cw.get('size_bytes')} B)"
        )
    else:
        lines.append(f"- compare_wav: `{cw.get('skipped') or cw.get('error') or 'FAIL'}`")
    lines.append("")
    return "\n".join(lines)


def build_track_b_from_blueprint(
    bp: SongBlueprint,
    out_dir: Path,
    no_pdf: bool = False,
    no_wav: bool = False,
) -> dict:
    """Run arrangement, engraving, round-trip, PDF, and WAV audit from a SongBlueprint."""
    song_out = safe_song_dir(out_dir, bp.song_id)
    song_out.mkdir(parents=True, exist_ok=True)

    accomp_notes = arrange_accompaniment(bp)
    violations = check_playability(accomp_notes)

    # 1. Lead sheet
    ls_score, ls_logical = build_leadsheet_score(bp, include_intro_ins=True)
    ls_xml = song_out / f"{bp.song_id}.leadsheet.musicxml"
    ls_mid = song_out / f"{bp.song_id}.leadsheet.mid"
    ls_pdf = song_out / f"{bp.song_id}.leadsheet.pdf"
    export_musicxml_and_midi(ls_score, ls_xml, ls_mid)
    ls_rt = verify_roundtrip(ls_xml, ls_mid, ls_logical, bp.bpm)

    # 2. 3-staff Piano-Vocal score
    pv_score, pv_logical = build_piano_vocal_score(bp, accomp_notes)
    pv_xml = song_out / f"{bp.song_id}.piano.musicxml"
    pv_mid = song_out / f"{bp.song_id}.piano.mid"
    pv_pdf = song_out / f"{bp.song_id}.piano.pdf"
    export_musicxml_and_midi(pv_score, pv_xml, pv_mid)
    pv_rt = verify_roundtrip(pv_xml, pv_mid, pv_logical, bp.bpm)

    outputs: dict[str, dict] = {}
    outputs["leadsheet_pdf"] = {"skipped": "--no-pdf"} if no_pdf else render_pdf(ls_xml, ls_pdf)
    outputs["piano_pdf"] = {"skipped": "--no-pdf"} if no_pdf else render_pdf(pv_xml, pv_pdf)

    # 3. Piano WAV & synced L/R Comparison WAV
    if no_wav:
        outputs["piano_wav"] = {"skipped": "--no-wav"}
        outputs["compare_wav"] = {"skipped": "--no-wav"}
    else:
        piano_wav = song_out / f"{bp.song_id}.piano.wav"
        outputs["piano_wav"] = render_wav(pv_xml, piano_wav)

        if bp.audio_path is not None and bp.audio_path.is_file() and bp.measures:
            synced_score = build_synced_playback_score(pv_score, bp.measures, strip_vocal=False)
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
        "key": f"{bp.key_tonic} {bp.key_mode}",
        "meter": f"{bp.meter_num}/{bp.meter_den}",
        "bpm": round(bp.bpm),
        "bpm_raw": bp.bpm,
        "n_measures": len(bp.measures),
        "sections": [s.label for s in bp.sections],
        "vocal_octave_shift": bp.vocal_octave_shift,
        "n_chords": bp.metadata.get("n_chords", len(bp.chords)),
        "n_slash_chords": bp.metadata.get(
            "n_slash_chords", sum(1 for c in bp.chords if c.respec_bass is not None)
        ),
        "n_vocal_notes": len(bp.vocal_notes),
        "n_ins_notes": len(bp.ins_notes),
        "n_accomp_notes": len(accomp_notes),
        "violations": violations,
        "roundtrip": {"leadsheet": ls_rt, "piano": pv_rt},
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
    ss2_dir: Path,
    out_dir: Path,
    vocal_octave_shift: str,
    no_pdf: bool,
    no_wav: bool,
    force: bool = False,
) -> dict:
    validate_song_id(song_id)
    run_sheetsage2(audio_path, ss2_dir, force=force)
    bp = load_blueprint_from_ss2(
        song_id=song_id,
        ss2_dir=ss2_dir,
        audio_path=audio_path,
        title=title,
        vocal_octave_shift=vocal_octave_shift,
    )
    return build_track_b_from_blueprint(bp, out_dir, no_pdf=no_pdf, no_wav=no_wav)


def _status_ok(val: dict) -> bool:
    return bool(val.get("ok") or (val.get("skipped") and not val.get("missing_dependency")))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="PianoSheet v2 Track B (SheetSage2 -> Lead Sheet + Piano-Vocal + WAV Audit)"
    )
    parser.add_argument("--batch-default", action="store_true", help="Run the 5 benchmark songs")
    parser.add_argument("--audio", type=Path, default=None, help="Single song audio path")
    parser.add_argument("--ss2-dir", type=Path, default=None, help="Single song SheetSage2 dir")
    parser.add_argument("--song-id", default=None, help="Override song_id (defaults to audio stem)")
    parser.add_argument("--title", default=None, help="Override display title on sheet")
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "results" / "v2-track-b")
    parser.add_argument("--only", default=None, help="Comma-separated song_ids (with --batch-default)")
    parser.add_argument("--vocal-octave-shift", choices=["auto", "0", "-12"], default="auto")
    parser.add_argument("--no-pdf", action="store_true")
    parser.add_argument("--no-wav", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)

    if args.self_test:
        from pianosheet.selftest import run_self_test

        return run_self_test()

    jobs: list[tuple[str, str | None, Path, Path]] = []
    if args.batch_default:
        only = {x.strip() for x in args.only.split(",") if x.strip()} if args.only else None
        for sid, title, audio_rel, ss2_rel in DEFAULT_BENCHMARKS:
            if only and sid not in only:
                continue
            jobs.append((sid, title, REPO_ROOT / audio_rel, REPO_ROOT / ss2_rel))
    elif args.audio is not None and args.ss2_dir is not None:
        sid = args.song_id or args.audio.stem
        jobs.append((sid, args.title, args.audio, args.ss2_dir))
    else:
        print("Error: specify --batch-default, --audio + --ss2-dir, or --self-test", file=sys.stderr)
        return 2

    if not jobs:
        print("Error: no matching jobs", file=sys.stderr)
        return 2

    failures: list[str] = []
    for i, (sid, title, audio_p, ss2_p) in enumerate(jobs, 1):
        print(f"[{i}/{len(jobs)}] {sid} ...", flush=True)
        try:
            rep = process_song(
                song_id=sid,
                title=title,
                audio_path=audio_p,
                ss2_dir=ss2_p,
                out_dir=args.out_dir,
                vocal_octave_shift=args.vocal_octave_shift,
                no_pdf=args.no_pdf,
                no_wav=args.no_wav,
            )
            ok = (
                len(rep["violations"]) == 0
                and rep["roundtrip"]["leadsheet"]["ok"]
                and rep["roundtrip"]["piano"]["ok"]
                and all(_status_ok(v) for v in rep["outputs"].values())
            )
            print(
                f"  key={rep['key']} bpm={rep['bpm']} meter={rep['meter']} "
                f"oct={rep['vocal_octave_shift']:+d} viol={len(rep['violations'])} "
                f"rt_ls={rep['roundtrip']['leadsheet']['ok']} rt_pv={rep['roundtrip']['piano']['ok']} "
                f"pdf_pv={rep['outputs']['piano_pdf'].get('pages', rep['outputs']['piano_pdf'].get('skipped'))}p "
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

    print(f"\nTrack B summary: {len(jobs) - len(failures)}/{len(jobs)} succeeded")
    if failures:
        for f in failures:
            print(f"  FAIL: {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
