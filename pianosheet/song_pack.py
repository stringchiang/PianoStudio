"""Self-contained .pianosheet.zip Schema v1 exporter (zero werkzeug dependency)."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Callable
import zipfile

from pianosheet.common import APP_VERSION, PianoSheetError, get_ffmpeg_exe, subprocess_text_kwargs
from pianosheet.score_assets import (
    _is_valid_segment,
    _read_variant_sync_map,
    inject_lyrics_for_score,
    load_or_synthesize_sync_map,
)

SCHEMA_VERSION = 1

_STORED_EXTS = {".mp3", ".pdf"}
_SAFE_VKEY_RE = re.compile(r"[^A-Za-z0-9_-]+")
_ALLOWED_STEM_FILES = (
    ("vocals", "vocals.mp3"),
    ("piano", "piano.mp3"),
    ("band", "band.mp3"),
)


def _validate_song_id(song_id: str) -> None:
    if not _is_valid_segment(song_id):
        raise PianoSheetError(f"Invalid song_id: {song_id!r}")


def pack_zip_path(song_id: str, results_root: Path) -> Path:
    """Return canonical path `results_root / 'v2-packs' / f'{song_id}.pianosheet.zip'`."""
    _validate_song_id(song_id)
    return results_root / "v2-packs" / f"{song_id}.pianosheet.zip"


def pack_meta_path(song_id: str, results_root: Path) -> Path:
    """Return canonical path `results_root / 'v2-packs' / f'{song_id}.pianosheet.meta.json'`."""
    _validate_song_id(song_id)
    return results_root / "v2-packs" / f"{song_id}.pianosheet.meta.json"


def _read_json_safe(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _safe_lyrics_revision(song_id: str, results_root: Path) -> tuple[dict | None, int | None]:
    lyr_path = results_root / "v2-lyrics" / song_id / "lyrics.json"
    data = _read_json_safe(lyr_path)
    if data is None:
        return None, None
    rev_raw = data.get("revision")
    try:
        rev = int(rev_raw) if rev_raw is not None else None
    except (TypeError, ValueError):
        rev = None
    return data, rev


def _lyrics_pdf_cache_path(song_id: str, prefix: str, revision: int | None, results_root: Path) -> Path | None:
    if revision is None:
        return None
    cand = results_root / "v2-lyrics" / song_id / "pdf_cache" / f"{prefix}_r{revision}_l1.pdf"
    return cand if cand.is_file() else None


def _collect_input_files(song_id: str, results_root: Path) -> list[tuple[str, Path]]:
    """Collect all source files that influence the exported song pack."""
    items: list[tuple[str, Path]] = []

    def add_if_file(rel_label: str, path: Path) -> None:
        if path.is_file():
            items.append((rel_label, path))

    # Track A
    ta_dir = results_root / "v2-track-a" / song_id
    if ta_dir.is_dir():
        for fn in (
            "report.json",
            "sync_map.json",
            f"{song_id}.piano.wav",
            f"{song_id}.compare.wav",
            f"{song_id}.piano.musicxml",
            f"{song_id}.piano.pdf",
            f"{song_id}.piano.mid",
        ):
            add_if_file(f"v2-track-a/{song_id}/{fn}", ta_dir / fn)

    # Track B
    tb_dir = results_root / "v2-track-b" / song_id
    if tb_dir.is_dir():
        for fn in (
            "report.json",
            "sync_map.json",
            f"{song_id}.piano.wav",
            f"{song_id}.compare.wav",
            f"{song_id}.piano.musicxml",
            f"{song_id}.leadsheet.musicxml",
            f"{song_id}.piano.pdf",
            f"{song_id}.leadsheet.pdf",
            f"{song_id}.piano.mid",
            f"{song_id}.leadsheet.mid",
        ):
            add_if_file(f"v2-track-b/{song_id}/{fn}", tb_dir / fn)

    # SheetSage2 playback.json candidates (used by load_or_synthesize_sync_map)
    for pb_rel in (
        f"v2-track-b/{song_id}/ss2/playback.json",
        f"stage3-v1-ab/{song_id}/ss2/playback.json",
    ):
        add_if_file(pb_rel, results_root / pb_rel)

    # Variants
    v_root = results_root / "v2-variants" / song_id
    variant_keys: list[str] = []
    if v_root.is_dir():
        for vdir in sorted(p for p in v_root.iterdir() if p.is_dir()):
            vkey = vdir.name
            if not _is_valid_segment(vkey):
                continue
            if not (vdir / "report.json").is_file():
                continue
            variant_keys.append(vkey)
            for fn in (
                "report.json",
                "sync_map.json",
                f"{song_id}.piano.wav",
                f"{song_id}.compare.wav",
                f"{song_id}.piano.musicxml",
                f"{song_id}.piano.pdf",
                f"{song_id}.piano.mid",
            ):
                add_if_file(f"v2-variants/{song_id}/{vkey}/{fn}", vdir / fn)

    # Stems (stems.json + bundled vocals/piano/band only; excludes no_piano/no_vocals)
    stems_dir = results_root / "v2-track-a" / song_id / "stems"
    if (stems_dir / "stems.json").is_file():
        add_if_file(f"v2-track-a/{song_id}/stems/stems.json", stems_dir / "stems.json")
        for _, fn in _ALLOWED_STEM_FILES:
            add_if_file(f"v2-track-a/{song_id}/stems/{fn}", stems_dir / fn)

    # Lyrics + revision-matched PDFs
    lyr_path = results_root / "v2-lyrics" / song_id / "lyrics.json"
    _, lyr_rev = _safe_lyrics_revision(song_id, results_root)
    if lyr_path.is_file():
        add_if_file(f"v2-lyrics/{song_id}/lyrics.json", lyr_path)
    if lyr_rev is not None:
        prefixes = ["a_piano", "b_piano", "b_leadsheet"]
        for vkey in variant_keys:
            safe_vkey = _SAFE_VKEY_RE.sub("_", vkey)
            prefixes.append(f"variant_{safe_vkey}")
        for prefix in prefixes:
            pdf_p = _lyrics_pdf_cache_path(song_id, prefix, lyr_rev, results_root)
            if pdf_p is not None:
                add_if_file(f"v2-lyrics/{song_id}/pdf_cache/{pdf_p.name}", pdf_p)

    return items


def compute_pack_fingerprint(
    song_id: str,
    results_root: Path,
    audio_bitrate: str = "160k",
) -> tuple[str, list[dict]]:
    """Compute a deterministic SHA-256 fingerprint over schema/app version, bitrate, and source stats."""
    _validate_song_id(song_id)
    raw_items = _collect_input_files(song_id, results_root)
    entries: list[dict] = []
    for rel_path, path in raw_items:
        try:
            st = path.stat()
        except OSError:
            continue
        entries.append(
            {
                "rel_path": rel_path.replace("\\", "/"),
                "size_bytes": int(st.st_size),
                "mtime_ns": int(st.st_mtime_ns),
            }
        )
    entries.sort(key=lambda e: e["rel_path"])

    payload = {
        "schema_version": SCHEMA_VERSION,
        "app_version": APP_VERSION,
        "audio_bitrate": str(audio_bitrate),
        "sources": [[e["rel_path"], e["size_bytes"], e["mtime_ns"]] for e in entries],
    }
    digest = hashlib.sha256(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
    return digest, entries


def _transcode_wav_to_mp3(
    wav_path: Path,
    mp3_path: Path,
    audio_bitrate: str,
    *,
    is_compare: bool = False,
) -> None:
    cmd = [
        get_ffmpeg_exe(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(wav_path),
        "-codec:a",
        "libmp3lame",
        "-b:a",
        str(audio_bitrate),
    ]
    if is_compare:
        cmd.extend(["-joint_stereo", "0"])
    cmd.append(str(mp3_path))

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            check=False,
            **subprocess_text_kwargs(),
        )
    except FileNotFoundError as exc:
        raise PianoSheetError(f"ffmpeg not found while transcoding {wav_path.name}: {exc}") from exc

    if proc.returncode != 0 or not mp3_path.is_file():
        err = (proc.stderr or "").strip()
        raise PianoSheetError(f"ffmpeg failed ({proc.returncode}) on {wav_path.name}: {err[:400]}")


def _zip_compress_type(arcname: str) -> int:
    return zipfile.ZIP_STORED if Path(arcname).suffix.lower() in _STORED_EXTS else zipfile.ZIP_DEFLATED


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp")
    data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    try:
        tmp_path.write_bytes(data)
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def export_song_pack(
    song_id: str,
    results_root: Path,
    out_zip_path: Path | None = None,
    audio_bitrate: str = "160k",
    force: bool = False,
    log_cb: Callable[[str], None] | None = None,
) -> dict:
    """Export a song's assets and manifest.json (Schema v1) to a .pianosheet.zip bundle."""
    _validate_song_id(song_id)

    def log(msg: str) -> None:
        if log_cb is not None:
            log_cb(msg)

    ta_dir = results_root / "v2-track-a" / song_id
    tb_dir = results_root / "v2-track-b" / song_id
    ta_rep_path = ta_dir / "report.json"
    tb_rep_path = tb_dir / "report.json"
    ta_rep = _read_json_safe(ta_rep_path)
    tb_rep = _read_json_safe(tb_rep_path)

    if ta_rep is None and tb_rep is None:
        raise PianoSheetError(f"Song {song_id!r} has neither Track A nor Track B report.json")

    zip_path = out_zip_path if out_zip_path is not None else pack_zip_path(song_id, results_root)
    meta_path = pack_meta_path(song_id, results_root) if out_zip_path is None else zip_path.with_suffix(".meta.json")
    zip_path.parent.mkdir(parents=True, exist_ok=True)

    fp_before, _ = compute_pack_fingerprint(song_id, results_root, audio_bitrate=audio_bitrate)
    if not force and zip_path.is_file() and meta_path.is_file():
        cached_meta = _read_json_safe(meta_path)
        if cached_meta and cached_meta.get("fingerprint") == fp_before and cached_meta.get("schema_version") == SCHEMA_VERSION:
            log(f"Pack cache hit for {song_id} ({fp_before[:10]})")
            return {
                "song_id": song_id,
                "zip_path": str(zip_path),
                "meta_path": str(meta_path),
                "fingerprint": fp_before,
                "cache_hit": True,
                "zip_bytes": int(zip_path.stat().st_size),
                "assets_total_bytes": int(cached_meta.get("assets_total_bytes") or 0),
                "audio_bitrate": str(audio_bitrate),
                "file_count": int(cached_meta.get("file_count") or 0),
                "schema_version": SCHEMA_VERSION,
                "app_version": APP_VERSION,
                "exported_at": str(cached_meta.get("exported_at") or ""),
            }

    log(f"Exporting song pack for {song_id} (bitrate={audio_bitrate})...")

    lyr_data, lyr_rev = _safe_lyrics_revision(song_id, results_root)
    lyr_path = results_root / "v2-lyrics" / song_id / "lyrics.json"
    has_lyrics = lyr_data is not None and lyr_path.is_file()

    # Determine title and updated_ts matching scan_songs()
    from pianosheet.score_assets import resolve_song_display_title

    title = resolve_song_display_title(song_id, ta_rep, tb_rep)
    updated_ts = 0.0
    for rep, rep_path in ((ta_rep, ta_rep_path), (tb_rep, tb_rep_path)):
        if rep is None:
            continue
        ts_val = float(rep["sort_ts"]) if rep.get("sort_ts") is not None else rep_path.stat().st_mtime
        if ts_val > updated_ts:
            updated_ts = ts_val

    tmp_zip_path = zip_path.with_name(f".{zip_path.name}.tmp")
    assets_total_bytes = 0
    file_count = 0

    try:
        with tempfile.TemporaryDirectory(prefix="pianosheet-pack-") as work_str:
            work_dir = Path(work_str)
            with zipfile.ZipFile(tmp_zip_path, "w") as zf:

                def add_bytes(arcname: str, data: bytes) -> None:
                    nonlocal assets_total_bytes, file_count
                    zf.writestr(arcname, data, compress_type=_zip_compress_type(arcname))
                    assets_total_bytes += len(data)
                    file_count += 1

                def add_file(arcname: str, src: Path) -> None:
                    nonlocal assets_total_bytes, file_count
                    zf.write(src, arcname=arcname, compress_type=_zip_compress_type(arcname))
                    assets_total_bytes += int(src.stat().st_size)
                    file_count += 1

                def add_wav_as_mp3(arcname: str, wav_src: Path, *, is_compare: bool) -> None:
                    mp3_out = work_dir / arcname.replace("/", "__")
                    _transcode_wav_to_mp3(wav_src, mp3_out, audio_bitrate, is_compare=is_compare)
                    add_file(arcname, mp3_out)

                # Lyrics JSON
                lyrics_file: str | None = None
                if has_lyrics:
                    lyrics_file = "lyrics/lyrics.json"
                    add_file(lyrics_file, lyr_path)

                # Track A
                track_a_entry: dict | None = None
                if ta_rep is not None:
                    ta_files: dict[str, str] = {}
                    if (ta_dir / f"{song_id}.piano.wav").is_file():
                        add_wav_as_mp3("track_a/piano.mp3", ta_dir / f"{song_id}.piano.wav", is_compare=False)
                        ta_files["piano_wav"] = "track_a/piano.mp3"
                    if (ta_dir / f"{song_id}.compare.wav").is_file():
                        add_wav_as_mp3("track_a/compare.mp3", ta_dir / f"{song_id}.compare.wav", is_compare=True)
                        ta_files["compare_wav"] = "track_a/compare.mp3"
                    xml_p = ta_dir / f"{song_id}.piano.musicxml"
                    if xml_p.is_file():
                        xml_bytes = xml_p.read_bytes()
                        add_bytes("track_a/piano.musicxml", xml_bytes)
                        ta_files["piano_musicxml"] = "track_a/piano.musicxml"
                        injected = inject_lyrics_for_score(
                            xml_bytes, "track-a", xml_p.name, song_id, results_root
                        )
                        if injected is not None:
                            add_bytes("track_a/piano_lyrics.musicxml", injected)
                            ta_files["piano_musicxml_lyrics"] = "track_a/piano_lyrics.musicxml"
                    if (ta_dir / f"{song_id}.piano.pdf").is_file():
                        add_file("track_a/piano.pdf", ta_dir / f"{song_id}.piano.pdf")
                        ta_files["piano_pdf"] = "track_a/piano.pdf"
                    lyr_pdf = _lyrics_pdf_cache_path(song_id, "a_piano", lyr_rev, results_root)
                    if lyr_pdf is not None:
                        add_file("track_a/piano_lyrics.pdf", lyr_pdf)
                        ta_files["piano_pdf_lyrics"] = "track_a/piano_lyrics.pdf"
                    if (ta_dir / f"{song_id}.piano.mid").is_file():
                        add_file("track_a/piano.mid", ta_dir / f"{song_id}.piano.mid")
                        ta_files["piano_mid"] = "track_a/piano.mid"
                    sm_a = load_or_synthesize_sync_map("track-a", song_id, results_root)
                    if sm_a is not None:
                        add_bytes("track_a/sync_map.json", json.dumps(sm_a, ensure_ascii=False).encode("utf-8"))
                        ta_files["sync_map"] = "track_a/sync_map.json"

                    track_a_entry = {
                        "key": ta_rep.get("key"),
                        "bpm": ta_rep.get("bpm"),
                        "meter": ta_rep.get("meter"),
                        "violations_count": len(ta_rep.get("violations", [])),
                        "roundtrip_ok": bool(ta_rep.get("roundtrip", {}).get("piano", {}).get("ok")),
                        "rms_ratio": ta_rep.get("separation", {}).get("rms_ratio"),
                        "sep_mode": ta_rep.get("separation", {}).get("mode"),
                        "grid_source": ta_rep.get("grid_source"),
                        "notes_lh": ta_rep.get("hand_split", {}).get("lh_notes"),
                        "notes_rh": ta_rep.get("hand_split", {}).get("rh_notes"),
                        "pdf_pages": ta_rep.get("outputs", {}).get("piano_pdf", {}).get("pages"),
                        "files": ta_files,
                    }

                # Track B
                track_b_entry: dict | None = None
                if tb_rep is not None:
                    tb_files: dict[str, str] = {}
                    if (tb_dir / f"{song_id}.piano.wav").is_file():
                        add_wav_as_mp3("track_b/piano.mp3", tb_dir / f"{song_id}.piano.wav", is_compare=False)
                        tb_files["piano_wav"] = "track_b/piano.mp3"
                    if (tb_dir / f"{song_id}.compare.wav").is_file():
                        add_wav_as_mp3("track_b/compare.mp3", tb_dir / f"{song_id}.compare.wav", is_compare=True)
                        tb_files["compare_wav"] = "track_b/compare.mp3"
                    p_xml = tb_dir / f"{song_id}.piano.musicxml"
                    if p_xml.is_file():
                        xml_bytes = p_xml.read_bytes()
                        add_bytes("track_b/piano.musicxml", xml_bytes)
                        tb_files["piano_musicxml"] = "track_b/piano.musicxml"
                        injected = inject_lyrics_for_score(
                            xml_bytes, "track-b", p_xml.name, song_id, results_root
                        )
                        if injected is not None:
                            add_bytes("track_b/piano_lyrics.musicxml", injected)
                            tb_files["piano_musicxml_lyrics"] = "track_b/piano_lyrics.musicxml"
                    ls_xml = tb_dir / f"{song_id}.leadsheet.musicxml"
                    if ls_xml.is_file():
                        xml_bytes = ls_xml.read_bytes()
                        add_bytes("track_b/leadsheet.musicxml", xml_bytes)
                        tb_files["leadsheet_musicxml"] = "track_b/leadsheet.musicxml"
                        injected = inject_lyrics_for_score(
                            xml_bytes, "track-b", ls_xml.name, song_id, results_root
                        )
                        if injected is not None:
                            add_bytes("track_b/leadsheet_lyrics.musicxml", injected)
                            tb_files["leadsheet_musicxml_lyrics"] = "track_b/leadsheet_lyrics.musicxml"
                    if (tb_dir / f"{song_id}.piano.pdf").is_file():
                        add_file("track_b/piano.pdf", tb_dir / f"{song_id}.piano.pdf")
                        tb_files["piano_pdf"] = "track_b/piano.pdf"
                    lyr_p_pdf = _lyrics_pdf_cache_path(song_id, "b_piano", lyr_rev, results_root)
                    if lyr_p_pdf is not None:
                        add_file("track_b/piano_lyrics.pdf", lyr_p_pdf)
                        tb_files["piano_pdf_lyrics"] = "track_b/piano_lyrics.pdf"
                    if (tb_dir / f"{song_id}.leadsheet.pdf").is_file():
                        add_file("track_b/leadsheet.pdf", tb_dir / f"{song_id}.leadsheet.pdf")
                        tb_files["leadsheet_pdf"] = "track_b/leadsheet.pdf"
                    lyr_ls_pdf = _lyrics_pdf_cache_path(song_id, "b_leadsheet", lyr_rev, results_root)
                    if lyr_ls_pdf is not None:
                        add_file("track_b/leadsheet_lyrics.pdf", lyr_ls_pdf)
                        tb_files["leadsheet_pdf_lyrics"] = "track_b/leadsheet_lyrics.pdf"
                    if (tb_dir / f"{song_id}.piano.mid").is_file():
                        add_file("track_b/piano.mid", tb_dir / f"{song_id}.piano.mid")
                        tb_files["piano_mid"] = "track_b/piano.mid"
                    if (tb_dir / f"{song_id}.leadsheet.mid").is_file():
                        add_file("track_b/leadsheet.mid", tb_dir / f"{song_id}.leadsheet.mid")
                        tb_files["leadsheet_mid"] = "track_b/leadsheet.mid"
                    sm_b = load_or_synthesize_sync_map("track-b", song_id, results_root)
                    if sm_b is not None:
                        add_bytes("track_b/sync_map.json", json.dumps(sm_b, ensure_ascii=False).encode("utf-8"))
                        tb_files["sync_map"] = "track_b/sync_map.json"

                    rt_b = tb_rep.get("roundtrip", {})
                    track_b_entry = {
                        "key": tb_rep.get("key"),
                        "bpm": tb_rep.get("bpm"),
                        "meter": tb_rep.get("meter"),
                        "violations_count": len(tb_rep.get("violations", [])),
                        "roundtrip_ok": bool(
                            rt_b.get("leadsheet", {}).get("ok") and rt_b.get("piano", {}).get("ok")
                        ),
                        "vocal_octave_shift": tb_rep.get("vocal_octave_shift", 0),
                        "n_slash_chords": tb_rep.get("n_slash_chords", 0),
                        "sections": tb_rep.get("sections", []),
                        "pdf_pages": tb_rep.get("outputs", {}).get("piano_pdf", {}).get("pages"),
                        "leadsheet_pages": tb_rep.get("outputs", {}).get("leadsheet_pdf", {}).get("pages"),
                        "files": tb_files,
                    }

                # Variants
                variants_entry: dict[str, dict] = {}
                v_root = results_root / "v2-variants" / song_id
                if v_root.is_dir():
                    for vdir in sorted(p for p in v_root.iterdir() if p.is_dir()):
                        vkey = vdir.name
                        if not _is_valid_segment(vkey):
                            continue
                        vrep = _read_json_safe(vdir / "report.json")
                        if vrep is None:
                            continue
                        vfiles: dict[str, str] = {}
                        prefix = f"variants/{vkey}"
                        if (vdir / f"{song_id}.piano.wav").is_file():
                            add_wav_as_mp3(f"{prefix}/piano.mp3", vdir / f"{song_id}.piano.wav", is_compare=False)
                            vfiles["piano_wav"] = f"{prefix}/piano.mp3"
                        if (vdir / f"{song_id}.compare.wav").is_file():
                            add_wav_as_mp3(f"{prefix}/compare.mp3", vdir / f"{song_id}.compare.wav", is_compare=True)
                            vfiles["compare_wav"] = f"{prefix}/compare.mp3"
                        vxml = vdir / f"{song_id}.piano.musicxml"
                        if vxml.is_file():
                            xml_bytes = vxml.read_bytes()
                            add_bytes(f"{prefix}/piano.musicxml", xml_bytes)
                            vfiles["piano_musicxml"] = f"{prefix}/piano.musicxml"
                            injected = inject_lyrics_for_score(
                                xml_bytes,
                                "variants",
                                vxml.name,
                                song_id,
                                results_root,
                                variant_key=vkey,
                            )
                            if injected is not None:
                                add_bytes(f"{prefix}/piano_lyrics.musicxml", injected)
                                vfiles["piano_musicxml_lyrics"] = f"{prefix}/piano_lyrics.musicxml"
                        if (vdir / f"{song_id}.piano.pdf").is_file():
                            add_file(f"{prefix}/piano.pdf", vdir / f"{song_id}.piano.pdf")
                            vfiles["piano_pdf"] = f"{prefix}/piano.pdf"
                        safe_vkey = _SAFE_VKEY_RE.sub("_", vkey)
                        v_lyr_pdf = _lyrics_pdf_cache_path(song_id, f"variant_{safe_vkey}", lyr_rev, results_root)
                        if v_lyr_pdf is not None:
                            add_file(f"{prefix}/piano_lyrics.pdf", v_lyr_pdf)
                            vfiles["piano_pdf_lyrics"] = f"{prefix}/piano_lyrics.pdf"
                        if (vdir / f"{song_id}.piano.mid").is_file():
                            add_file(f"{prefix}/piano.mid", vdir / f"{song_id}.piano.mid")
                            vfiles["piano_mid"] = f"{prefix}/piano.mid"
                        vsm = _read_variant_sync_map(song_id, vkey, results_root)
                        if vsm is not None:
                            add_bytes(f"{prefix}/sync_map.json", json.dumps(vsm, ensure_ascii=False).encode("utf-8"))
                            vfiles["sync_map"] = f"{prefix}/sync_map.json"

                        variants_entry[vkey] = {
                            "variant_key": vkey,
                            "profile": vrep.get("profile"),
                            "key_mode": vrep.get("key_mode"),
                            "fingering": bool(vrep.get("fingering")),
                            "key": vrep.get("key"),
                            "original_key": vrep.get("original_key") or vrep.get("key"),
                            "transpose_semitones": int(vrep.get("transpose_semitones") or 0),
                            "meter": vrep.get("meter"),
                            "bpm": vrep.get("bpm"),
                            "solo_source": vrep.get("solo_source"),
                            "notes_lh": vrep.get("notes_lh"),
                            "notes_rh": vrep.get("notes_rh"),
                            "violations_count": len(vrep.get("violations", [])),
                            "roundtrip_ok": bool(vrep.get("roundtrip", {}).get("piano", {}).get("ok")),
                            "pdf_pages": vrep.get("outputs", {}).get("piano_pdf", {}).get("pages"),
                            "compare_skipped": vrep.get("outputs", {}).get("compare_wav", {}).get("skipped"),
                            "aliased_track_a": bool(vrep.get("aliased_track_a")),
                            "files": vfiles,
                        }

                # Stems (copy existing vocals/piano/band MP3s directly; exclude no_piano/no_vocals)
                stems_entry: dict | None = None
                stems_dir = results_root / "v2-track-a" / song_id / "stems"
                stems_meta = _read_json_safe(stems_dir / "stems.json")
                if stems_meta is not None:
                    sfiles: dict[str, str] = {}
                    for key, fn in _ALLOWED_STEM_FILES:
                        src = stems_dir / fn
                        if src.is_file():
                            arcname = f"stems/{fn}"
                            add_file(arcname, src)
                            sfiles[key] = arcname
                    if "vocals" in sfiles and "piano" in sfiles:
                        stems_entry = {
                            "mode": stems_meta.get("mode", "piano"),
                            "duration_s": float(stems_meta.get("duration_s") or 0.0),
                            "has_band": bool(stems_meta.get("has_band", "band" in sfiles)),
                            "files": sfiles,
                        }

                exported_at = datetime.now(timezone.utc).isoformat()
                manifest = {
                    "schema_version": SCHEMA_VERSION,
                    "app_version": APP_VERSION,
                    "exported_at": exported_at,
                    "song": {
                        "song_id": song_id,
                        "title": title,
                        "updated_ts": updated_ts,
                        "has_track_a": track_a_entry is not None,
                        "has_track_b": track_b_entry is not None,
                        "has_lyrics": has_lyrics,
                        "lyrics_revision": lyr_rev if has_lyrics else None,
                        "lyrics_grid_source": (
                            (lyr_data.get("grid_source") or lyr_data.get("mode"))
                            if (has_lyrics and lyr_data is not None)
                            else None
                        ),
                        "track_a": track_a_entry,
                        "track_b": track_b_entry,
                        "variants": variants_entry,
                        "stems": stems_entry,
                        "lyrics_file": lyrics_file,
                    },
                    "assets_total_bytes": assets_total_bytes,
                }
                manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
                zf.writestr("manifest.json", manifest_bytes, compress_type=zipfile.ZIP_DEFLATED)

        os.replace(tmp_zip_path, zip_path)
    finally:
        if tmp_zip_path.exists():
            try:
                tmp_zip_path.unlink()
            except OSError:
                pass

    fp_after, _ = compute_pack_fingerprint(song_id, results_root, audio_bitrate=audio_bitrate)
    if fp_before == fp_after:
        meta_payload = {
            "song_id": song_id,
            "schema_version": SCHEMA_VERSION,
            "app_version": APP_VERSION,
            "audio_bitrate": str(audio_bitrate),
            "fingerprint": fp_after,
            "exported_at": exported_at,
            "zip_bytes": int(zip_path.stat().st_size),
            "assets_total_bytes": assets_total_bytes,
            "file_count": file_count,
        }
        _write_json_atomic(meta_path, meta_payload)
    else:
        log(f"Inputs changed during export of {song_id}; skipping meta.json write")

    return {
        "song_id": song_id,
        "zip_path": str(zip_path),
        "meta_path": str(meta_path),
        "fingerprint": fp_before,
        "cache_hit": False,
        "zip_bytes": int(zip_path.stat().st_size),
        "assets_total_bytes": assets_total_bytes,
        "audio_bitrate": str(audio_bitrate),
        "file_count": file_count,
        "schema_version": SCHEMA_VERSION,
        "app_version": APP_VERSION,
        "exported_at": exported_at,
    }
