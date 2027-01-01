"""Self-contained .pianosheet.zip Schema v1 exporter (zero werkzeug dependency)."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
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
MAX_SINGLE_PACK_BYTES = int(3.5 * 1024 * 1024 * 1024)
MAX_SINGLE_PACK_FILES = 65000


def _safe_sort_ts(val: object, fallback: float) -> float:
    if val is None:
        return fallback
    try:
        parsed = float(val)
    except (TypeError, ValueError):
        return fallback
    return parsed if math.isfinite(parsed) else fallback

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


def _lyrics_pdf_cache_path(
    song_id: str,
    prefix: str,
    revision: int | None,
    results_root: Path,
    *,
    xml_path: Path | None = None,
    sync_map: dict | None = None,
    solo_meta: dict | None = None,
    target: str | None = None,
    variant_key: str | None = None,
) -> Path | None:
    if revision is None:
        return None
    cache_dir = results_root / "v2-lyrics" / song_id / "pdf_cache"
    from pianosheet.score_assets import lyrics_pdf_cache_filename, resolve_lyrics_pdf_cache_filename

    if xml_path is not None and xml_path.is_file():
        fp_cand = cache_dir / lyrics_pdf_cache_filename(prefix, revision, xml_path, sync_map=sync_map, solo_meta=solo_meta)
        if fp_cand.is_file():
            return fp_cand
    if target is not None:
        fp_name = resolve_lyrics_pdf_cache_filename(song_id, target, variant_key, revision, results_root)
        if fp_name:
            fp_cand = cache_dir / fp_name
            if fp_cand.is_file():
                return fp_cand
    cand = cache_dir / f"{prefix}_r{revision}_l1.pdf"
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

    # Stems (stems.json + bundled vocals/piano/band + any shifted stem subdirectories)
    stems_dir = results_root / "v2-track-a" / song_id / "stems"
    if (stems_dir / "stems.json").is_file():
        add_if_file(f"v2-track-a/{song_id}/stems/stems.json", stems_dir / "stems.json")
        for _, fn in _ALLOWED_STEM_FILES:
            add_if_file(f"v2-track-a/{song_id}/stems/{fn}", stems_dir / fn)
        from pianosheet.piano_sep import parse_shift_tag

        for sub in sorted(p for p in stems_dir.iterdir() if p.is_dir()):
            if parse_shift_tag(sub.name) is None:
                continue
            if not (sub / "meta.json").is_file():
                continue
            add_if_file(f"v2-track-a/{song_id}/stems/{sub.name}/meta.json", sub / "meta.json")
            for _, fn in _ALLOWED_STEM_FILES:
                add_if_file(f"v2-track-a/{song_id}/stems/{sub.name}/{fn}", sub / fn)

    # Lyrics + revision-matched PDFs
    lyr_path = results_root / "v2-lyrics" / song_id / "lyrics.json"
    _, lyr_rev = _safe_lyrics_revision(song_id, results_root)
    if lyr_path.is_file():
        add_if_file(f"v2-lyrics/{song_id}/lyrics.json", lyr_path)
    if lyr_rev is not None:
        for prefix, tgt, vk in (
            ("a_piano", "a_piano", None),
            ("b_piano", "b_piano", None),
            ("b_leadsheet", "b_leadsheet", None),
        ):
            pdf_p = _lyrics_pdf_cache_path(song_id, prefix, lyr_rev, results_root, target=tgt, variant_key=vk)
            if pdf_p is not None:
                add_if_file(f"v2-lyrics/{song_id}/pdf_cache/{pdf_p.name}", pdf_p)
        for vkey in variant_keys:
            safe_vkey = _SAFE_VKEY_RE.sub("_", vkey)
            pdf_p = _lyrics_pdf_cache_path(song_id, f"variant_{safe_vkey}", lyr_rev, results_root, target="variant", variant_key=vkey)
            if pdf_p is not None:
                add_if_file(f"v2-lyrics/{song_id}/pdf_cache/{pdf_p.name}", pdf_p)

    return items


def _is_valid_pack_zip(zip_path: Path) -> bool:
    """Return True iff zip_path is a readable ZIP containing a valid JSON manifest.json."""
    if not zip_path.is_file():
        return False
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            if "manifest.json" not in zf.namelist():
                return False
            data = json.loads(zf.read("manifest.json").decode("utf-8"))
            return isinstance(data, dict)
    except (OSError, zipfile.BadZipFile, KeyError, UnicodeDecodeError, json.JSONDecodeError):
        return False


def _file_content_digest(path: Path, size_bytes: int) -> str:
    """Full SHA-256[:16] for files <=2MB; size + head/tail 64KB SHA-256[:16] for larger binaries."""
    h = hashlib.sha256()
    if size_bytes <= 2 * 1024 * 1024:
        with path.open("rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                h.update(chunk)
    else:
        chunk_sz = 65536
        h.update(str(size_bytes).encode("ascii"))
        h.update(b"\0")
        with path.open("rb") as f:
            h.update(f.read(chunk_sz))
            f.seek(max(0, size_bytes - chunk_sz))
            h.update(f.read(chunk_sz))
    return h.hexdigest()[:16]


def compute_pack_fingerprint(
    song_id: str,
    results_root: Path,
    audio_bitrate: str = "160k",
) -> tuple[str, list[dict]]:
    """Compute a deterministic SHA-256 fingerprint over schema/app version, bitrate, and source stats + content digest."""
    _validate_song_id(song_id)
    raw_items = _collect_input_files(song_id, results_root)
    entries: list[dict] = []
    for rel_path, path in raw_items:
        try:
            st = path.stat()
            content_fp = _file_content_digest(path, int(st.st_size))
        except OSError:
            continue
        entries.append(
            {
                "rel_path": rel_path.replace("\\", "/"),
                "size_bytes": int(st.st_size),
                "mtime_ns": int(st.st_mtime_ns),
                "content_fp": content_fp,
            }
        )
    entries.sort(key=lambda e: e["rel_path"])

    payload = {
        "schema_version": SCHEMA_VERSION,
        "app_version": APP_VERSION,
        "audio_bitrate": str(audio_bitrate),
        "sources": [[e["rel_path"], e["size_bytes"], e["mtime_ns"], e["content_fp"]] for e in entries],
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
        if (
            cached_meta
            and cached_meta.get("fingerprint") == fp_before
            and cached_meta.get("schema_version") == SCHEMA_VERSION
            and _is_valid_pack_zip(zip_path)
        ):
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
        ts_val = _safe_sort_ts(rep.get("sort_ts"), rep_path.stat().st_mtime)
        if ts_val > updated_ts:
            updated_ts = ts_val

    tmp_zip_path = zip_path.with_name(f".{zip_path.name}.tmp")
    assets_total_bytes = 0
    file_count = 0

    try:
        with tempfile.TemporaryDirectory(prefix="pianosheet-pack-") as work_str:
            work_dir = Path(work_str)
            with zipfile.ZipFile(tmp_zip_path, "w", allowZip64=False) as zf:

                def add_bytes(arcname: str, data: bytes) -> None:
                    nonlocal assets_total_bytes, file_count
                    if file_count + 1 > MAX_SINGLE_PACK_FILES or assets_total_bytes + len(data) > MAX_SINGLE_PACK_BYTES:
                        raise PianoSheetError("Single song pack exceeds ZIP32 size/file limit")
                    zf.writestr(arcname, data, compress_type=_zip_compress_type(arcname))
                    assets_total_bytes += len(data)
                    file_count += 1

                def add_file(arcname: str, src: Path) -> None:
                    nonlocal assets_total_bytes, file_count
                    src_size = int(src.stat().st_size)
                    if file_count + 1 > MAX_SINGLE_PACK_FILES or assets_total_bytes + src_size > MAX_SINGLE_PACK_BYTES:
                        raise PianoSheetError("Single song pack exceeds ZIP32 size/file limit")
                    zf.write(src, arcname=arcname, compress_type=_zip_compress_type(arcname))
                    assets_total_bytes += src_size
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
                    lyr_pdf = _lyrics_pdf_cache_path(song_id, "a_piano", lyr_rev, results_root, target="a_piano")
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
                    lyr_p_pdf = _lyrics_pdf_cache_path(song_id, "b_piano", lyr_rev, results_root, target="b_piano")
                    if lyr_p_pdf is not None:
                        add_file("track_b/piano_lyrics.pdf", lyr_p_pdf)
                        tb_files["piano_pdf_lyrics"] = "track_b/piano_lyrics.pdf"
                    if (tb_dir / f"{song_id}.leadsheet.pdf").is_file():
                        add_file("track_b/leadsheet.pdf", tb_dir / f"{song_id}.leadsheet.pdf")
                        tb_files["leadsheet_pdf"] = "track_b/leadsheet.pdf"
                    lyr_ls_pdf = _lyrics_pdf_cache_path(song_id, "b_leadsheet", lyr_rev, results_root, target="b_leadsheet")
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
                    for vdir in sorted(p for p in v_root.iterdir() if p.is_dir() and not p.name.startswith(".")):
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
                        v_lyr_pdf = _lyrics_pdf_cache_path(song_id, f"variant_{safe_vkey}", lyr_rev, results_root, target="variant", variant_key=vkey)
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

                # Stems (copy existing vocals/piano/band MP3s + any valid shift_* subdirectories)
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
                        from pianosheet.piano_sep import parse_shift_tag

                        shifted_entries: dict[str, dict] = {}
                        for sub in sorted(p for p in stems_dir.iterdir() if p.is_dir()):
                            st_val = parse_shift_tag(sub.name)
                            if st_val is None:
                                continue
                            smeta = _read_json_safe(sub / "meta.json")
                            if smeta is None:
                                continue
                            sh_files: dict[str, str] = {}
                            for key, fn in _ALLOWED_STEM_FILES:
                                src = sub / fn
                                if src.is_file():
                                    arcname = f"stems/{sub.name}/{fn}"
                                    add_file(arcname, src)
                                    sh_files[key] = arcname
                            if "vocals" in sh_files and "piano" in sh_files:
                                shifted_entries[str(st_val)] = {
                                    "semitones": st_val,
                                    "duration_s": float(smeta.get("duration_s") or stems_meta.get("duration_s") or 0.0),
                                    "has_band": bool(smeta.get("has_band", "band" in sh_files)),
                                    "files": sh_files,
                                }
                        stems_entry = {
                            "mode": stems_meta.get("mode", "piano"),
                            "duration_s": float(stems_meta.get("duration_s") or 0.0),
                            "has_band": bool(stems_meta.get("has_band", "band" in sfiles)),
                            "files": sfiles,
                        }
                        if shifted_entries:
                            stems_entry["shifted"] = shifted_entries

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
    except zipfile.LargeZipFile as exc:
        raise PianoSheetError("Single song pack exceeds ZIP32 4 GiB limit") from exc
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


BUNDLE_SCHEMA_VERSION = 1
MAX_SINGLE_PACK_BYTES = int(3.5 * 1024 * 1024 * 1024)
MAX_SINGLE_PACK_FILES = 65000


def _safe_sort_ts(val: object, fallback: float) -> float:
    if val is None:
        return fallback
    try:
        parsed = float(val)
    except (TypeError, ValueError):
        return fallback
    return parsed if math.isfinite(parsed) else fallback
MAX_BUNDLE_SONGS = 50
MAX_BUNDLE_BYTES = int(3.5 * 1024 * 1024 * 1024)
DEFAULT_PREWARM_OPTIONS: dict[str, bool] = {
    "accomp_novice": True,
    "accomp_beginner": True,
    "solo_simplified": False,
    "solo_standard": False,
    "solo_concert": False,
    "white_key": False,
    "lyrics_pdf": True,
}


def normalize_prewarm_options(raw: dict | None) -> dict[str, bool]:
    out = dict(DEFAULT_PREWARM_OPTIONS)
    if isinstance(raw, dict):
        for key in DEFAULT_PREWARM_OPTIONS:
            if key in raw:
                out[key] = bool(raw[key])
    return out


def resolve_prewarm_targets(
    song_id: str, results_root: Path, options: dict | None = None
) -> list[tuple[str, str, bool]]:
    opts = normalize_prewarm_options(options)

    from pianosheet.simplify import resolve_song_sources

    srcs = resolve_song_sources(song_id, results_root)
    has_raw_mid = srcs.get("raw_transkun_mid") is not None
    has_ss2 = srcs.get("ss2_dir") is not None

    targets: list[tuple[str, str, bool]] = []
    seen: set[tuple[str, str, bool]] = set()

    def add(profile: str, key_mode: str, fingering: bool) -> None:
        target = (profile, key_mode, fingering)
        if target not in seen:
            seen.add(target)
            targets.append(target)

    if has_raw_mid:
        if opts["white_key"]:
            add("original", "c_am", False)

        if opts["accomp_novice"]:
            add("accomp_novice", "original", True)
            if opts["white_key"]:
                add("accomp_novice", "c_am", True)

        if opts["accomp_beginner"]:
            add("accomp_beginner", "original", True)
            if opts["white_key"]:
                add("accomp_beginner", "c_am", True)

        if opts["solo_simplified"]:
            add("solo_novice", "original", True)
            add("solo_beginner", "original", True)
            if opts["white_key"]:
                add("solo_novice", "c_am", True)
                add("solo_beginner", "c_am", True)

    elif has_ss2:
        if opts["solo_simplified"] or opts["accomp_novice"]:
            add("solo_novice", "original", True)
            if opts["white_key"]:
                add("solo_novice", "c_am", True)

        if opts["solo_simplified"] or opts["accomp_beginner"]:
            add("solo_beginner", "original", True)
            if opts["white_key"]:
                add("solo_beginner", "c_am", True)

    if has_raw_mid or has_ss2:
        for opt_key in ("solo_standard", "solo_concert"):
            if opts.get(opt_key):
                add(opt_key, "original", True)
                if opts["white_key"]:
                    add(opt_key, "c_am", True)

    return targets


def _parse_report_key_pair(key_str: str | None) -> tuple[str, str] | None:
    if not isinstance(key_str, str):
        return None
    parts = key_str.strip().split()
    if not parts:
        return None
    tonic = parts[0]
    mode = parts[1].lower() if len(parts) >= 2 else "major"
    if mode not in {"major", "minor"}:
        mode = "major"
    return tonic, mode


def ensure_white_key_shifted_stems(
    song_id: str,
    results_root: Path,
    *,
    include_white_key: bool = False,
    shift_stems_fn: Callable | None = None,
    audio_bitrate: str = "160k",
    log_cb: Callable[[str], None] | None = None,
) -> list[int]:
    """Ensure shifted stems exist for white-key (c_am) variants; degrades gracefully on PianoSheetError."""
    from pianosheet.piano_sep import build_shifted_stems
    from pianosheet.simplify import compute_white_key_shift

    _validate_song_id(song_id)
    stems_dir = results_root / "v2-track-a" / song_id / "stems"
    if not (stems_dir / "stems.json").is_file():
        return []

    shifts_needed: set[int] = set()
    variants_root = results_root / "v2-variants" / song_id
    if variants_root.is_dir():
        for vdir in sorted(p for p in variants_root.iterdir() if p.is_dir()):
            vrep = _read_json_safe(vdir / "report.json")
            if not vrep:
                continue
            if vrep.get("key_mode") == "c_am":
                try:
                    st = int(vrep.get("transpose_semitones") or 0)
                except (TypeError, ValueError):
                    st = 0
                if -6 <= st <= 6 and st != 0:
                    shifts_needed.add(st)

    if include_white_key and not shifts_needed:
        for rep_p in (
            results_root / "v2-track-a" / song_id / "report.json",
            results_root / "v2-track-b" / song_id / "report.json",
        ):
            rep = _read_json_safe(rep_p)
            pair = _parse_report_key_pair(rep.get("key") if rep else None)
            if pair is not None:
                try:
                    _, _, st = compute_white_key_shift(pair[0], pair[1])
                except Exception:
                    st = 0
                if -6 <= st <= 6 and st != 0:
                    shifts_needed.add(st)
                break

    if not shifts_needed:
        return []

    shifter = shift_stems_fn or build_shifted_stems
    done: list[int] = []
    for st in sorted(shifts_needed):
        if log_cb is not None:
            log_cb(f"正在產生白鍵變調分軌：{song_id} ({st:+d} 半音)")
        try:
            shifter(song_id, st, results_root, audio_bitrate=audio_bitrate, force=False)
            done.append(st)
        except PianoSheetError as exc:
            if log_cb is not None:
                log_cb(f"白鍵變調分軌跳過（{exc}）")
    return done


def prewarm_and_pack_song(
    song_id: str,
    results_root: Path,
    options: dict | None = None,
    *,
    run_variant_fn: Callable | None = None,
    render_lyrics_pdf_fn: Callable | None = None,
    shift_stems_fn: Callable | None = None,
    pack_exporter: Callable | None = None,
    variant_lock: threading.Lock | None = None,
    audio_bitrate: str = "160k",
    log_cb: Callable[[str], None] | None = None,
) -> dict:
    from contextlib import nullcontext

    from pianosheet.score_assets import get_song_op_lock
    from pianosheet.simplify import make_variant_key

    _validate_song_id(song_id)
    opts = normalize_prewarm_options(options)

    with get_song_op_lock(song_id):
        targets = resolve_prewarm_targets(song_id, results_root, opts)

        from pianosheet.simplify import is_variant_cache_valid

        for profile, key_mode, fingering in targets:
            vkey = make_variant_key(profile, key_mode, fingering)
            variant_dir = results_root / "v2-variants" / song_id / vkey
            report_path = variant_dir / "report.json"
            musicxml_path = variant_dir / f"{song_id}.piano.musicxml"
            pdf_path = variant_dir / f"{song_id}.piano.pdf"

            has_meta_and_xml = report_path.is_file() and musicxml_path.is_file()
            pdf_skipped = False
            cache_valid = False
            if has_meta_and_xml:
                rep_doc = _read_json_safe(report_path)
                cache_valid = is_variant_cache_valid(profile, rep_doc)
                if isinstance(rep_doc, dict):
                    pdf_info = rep_doc.get("pdf") if isinstance(rep_doc.get("pdf"), dict) else {}
                    pdf_skipped = bool(pdf_info.get("skipped"))
            has_pdf_or_skip = pdf_path.is_file() or pdf_skipped

            if not (has_meta_and_xml and has_pdf_or_skip and cache_valid):
                if run_variant_fn is not None:
                    need_force = (has_meta_and_xml and not has_pdf_or_skip) or (has_meta_and_xml and not cache_valid)
                    if log_cb is not None:
                        log_cb(f"正在預熱 {song_id}：{vkey}")

                    lock_context = variant_lock if variant_lock is not None else nullcontext()
                    with lock_context:
                        run_variant_fn(song_id, profile, key_mode, fingering, force=need_force)

        ensure_white_key_shifted_stems(
            song_id,
            results_root,
            include_white_key=opts["white_key"],
            shift_stems_fn=shift_stems_fn,
            audio_bitrate=audio_bitrate,
            log_cb=log_cb,
        )

        if opts["lyrics_pdf"] and render_lyrics_pdf_fn is not None:
            lyr_data, lyr_rev = _safe_lyrics_revision(song_id, results_root)

            if lyr_data is not None and lyr_rev is not None:
                pdf_cache_dir = results_root / "v2-lyrics" / song_id / "pdf_cache"
                candidates: list[tuple[str, str | None, str]] = []

                if (results_root / "v2-track-a" / song_id / f"{song_id}.piano.musicxml").is_file():
                    candidates.append(("a_piano", None, "a_piano"))
                if (results_root / "v2-track-b" / song_id / f"{song_id}.piano.musicxml").is_file():
                    candidates.append(("b_piano", None, "b_piano"))
                if (results_root / "v2-track-b" / song_id / f"{song_id}.leadsheet.musicxml").is_file():
                    candidates.append(("b_leadsheet", None, "b_leadsheet"))

                variants_root = results_root / "v2-variants" / song_id
                if variants_root.is_dir():
                    for vdir in sorted(variants_root.iterdir()):
                        if not vdir.is_dir():
                            continue
                        if (vdir / f"{song_id}.piano.musicxml").is_file():
                            candidates.append(("variant", vdir.name, f"variant_{vdir.name}"))

                for target, variant_key, prefix in candidates:
                    expected_pdf = _lyrics_pdf_cache_path(
                        song_id, prefix, lyr_rev, results_root, target=target, variant_key=variant_key
                    )
                    if expected_pdf is None or expected_pdf.stat().st_size == 0:
                        if log_cb is not None:
                            log_cb(f"正在產生歌詞 PDF：{song_id} / {prefix}")
                        render_lyrics_pdf_fn(song_id, target, variant_key, results_root)

        return (pack_exporter or export_song_pack)(
            song_id,
            results_root,
            audio_bitrate=audio_bitrate,
            log_cb=log_cb,
        )


def build_song_bundle(
    song_entries: list[dict],
    out_zip_path: Path,
    *,
    max_songs: int = MAX_BUNDLE_SONGS,
    max_bytes: int = MAX_BUNDLE_BYTES,
) -> dict:
    if len(song_entries) < 2:
        raise PianoSheetError("合輯至少需要 2 首曲目")
    if len(song_entries) > max_songs:
        raise PianoSheetError(f"單次合輯最多支援 {max_songs} 首曲目，請分批傳送")

    seen_song_ids: set[str] = set()
    validated_entries: list[tuple[str, str, Path, int, str]] = []

    for entry in song_entries:
        try:
            song_id = entry["song_id"]
            title = entry["title"]
            zip_path = Path(entry["zip_path"])
        except (KeyError, TypeError, ValueError) as exc:
            raise PianoSheetError("合輯曲目資訊不完整或格式錯誤") from exc

        _validate_song_id(song_id)

        if not isinstance(title, str):
            raise PianoSheetError("合輯曲目標題必須為字串")
        if song_id in seen_song_ids:
            raise PianoSheetError(f"合輯包含重複曲目：{song_id}")
        if not zip_path.is_file():
            raise PianoSheetError(f"曲目封包檔案不存在：{zip_path}")

        seen_song_ids.add(song_id)
        size = int(zip_path.stat().st_size)
        arcname = f"packs/{song_id}.pianosheet.zip"
        validated_entries.append((song_id, title, zip_path, size, arcname))

    total_size = sum(item[3] for item in validated_entries) + 64 * 1024
    if total_size >= max_bytes:
        raise PianoSheetError("合輯總大小超過 3.5 GiB 上限，請分批傳送")

    out_zip_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_zip_path.with_name(f".{out_zip_path.name}.tmp")

    songs_manifest = [
        {
            "song_id": song_id,
            "title": title,
            "arcname": arcname,
            "size_bytes": size,
        }
        for song_id, title, _zip_path, size, arcname in validated_entries
    ]
    manifest = {
        "bundle_schema_version": BUNDLE_SCHEMA_VERSION,
        "kind": "pianosheet_bundle",
        "app_version": APP_VERSION,
        "exported_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "song_count": len(songs_manifest),
        "songs": songs_manifest,
    }

    try:
        with zipfile.ZipFile(
            tmp_path,
            "w",
            compression=zipfile.ZIP_STORED,
            allowZip64=False,
        ) as bundle_zip:
            bundle_zip.writestr(
                "bundle_manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
                compress_type=zipfile.ZIP_STORED,
            )

            for _song_id, _title, zip_path, _size, arcname in validated_entries:
                bundle_zip.write(
                    zip_path,
                    arcname=arcname,
                    compress_type=zipfile.ZIP_STORED,
                )

        os.replace(tmp_path, out_zip_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    return {
        "zip_path": str(out_zip_path),
        "song_count": len(songs_manifest),
        "size_bytes": int(out_zip_path.stat().st_size),
        "bundle_schema_version": BUNDLE_SCHEMA_VERSION,
        "songs": songs_manifest,
    }
