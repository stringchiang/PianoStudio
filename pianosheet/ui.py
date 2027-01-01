"""PianoStudio — Local zero-dependency Web UI (powered by werkzeug).

Usage:
    python -m pianosheet.ui
    python -m pianosheet.ui --port 7860 --no-browser
    python -m pianosheet.ui --self-test
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
import json
import math
import mimetypes
import os
import queue
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
import webbrowser
from pathlib import Path
from typing import Callable

from werkzeug.serving import make_server
from werkzeug.utils import send_file
from werkzeug.wrappers import Request, Response

from pianosheet.common import APP_VERSION, get_data_dir, get_guide_dir, get_hardware_info
from pianosheet.lan_share import LanShareManager
from pianosheet.score_assets import (
    TRACK_DIR_MAP,
    _is_valid_segment,
    _read_variant_solo_source,
    _read_variant_sync_map,
    _resolve_xml_view_kind,
    _safe_result_path,
    _safe_variant_path,
    get_song_op_lock,
    inject_lyrics_for_score,
    load_or_synthesize_sync_map,
    rename_song_metadata,
    resolve_song_display_title,
)
from pianosheet.song_pack import (
    SCHEMA_VERSION as PACK_SCHEMA_VERSION,
    _is_valid_pack_zip,
    compute_pack_fingerprint,
    export_song_pack,
    pack_meta_path,
    pack_zip_path,
)

ALLOWED_AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".oga", ".m4a", ".aac", ".opus", ".wma"}
STATIC_DIR = Path(__file__).resolve().parent / "ui_static"
LYRICS_CJK_STYLE_PATH = Path(__file__).resolve().parent / "lyrics_cjk.mss"

STATIC_ALLOWED_FILES = frozenset({
    "style.css",
    "app.js",
    "piano_roll.js",
    "jianpu_renderer.js",
    "piano_sampler.js",
    "midi_practice.js",
    "lyrics_ui.js",
    "practice_tools.js",
    "opensheetmusicdisplay.min.js",
    "storage_adapter.js",
    "vendor/fflate.min.js",
    "vendor/jsQR.min.js",
    "samples/piano/manifest.json",
    "samples/piano/piano_bank.bin",
})
_STATIC_IMMUTABLE_FILES = frozenset({
    "opensheetmusicdisplay.min.js",
    "vendor/fflate.min.js",
    "vendor/jsQR.min.js",
    "samples/piano/manifest.json",
    "samples/piano/piano_bank.bin",
})

MIME_OVERRIDES = {
    ".pdf": "application/pdf",
    ".wav": "audio/wav",
    ".mp4": "video/mp4",
    ".vtt": "text/vtt; charset=utf-8",
    ".srt": "text/plain; charset=utf-8",
    ".musicxml": "application/xml; charset=utf-8",
    ".xml": "application/xml; charset=utf-8",
    ".mid": "audio/midi",
    ".midi": "audio/midi",
    ".md": "text/plain; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".zip": "application/zip",
    ".webmanifest": "application/manifest+json",
    ".bin": "application/octet-stream",
}

_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")
_UNSAFE_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def sanitize_song_id(filename: str) -> str:
    """Convert an arbitrary upload filename into a safe cross-platform song_id stem."""
    stem = Path(filename).stem.strip()
    stem = _UNSAFE_CHARS_RE.sub("_", stem)
    stem = re.sub(r"\.{2,}", "_", stem)
    stem = re.sub(r"[\s_]+", "_", stem).strip("._- ")
    return stem[:80] if stem else "song"


def _file_url(track_key: str, song_id: str, filename: str) -> str:
    return (
        f"/files/{urllib.parse.quote(track_key)}/"
        f"{urllib.parse.quote(song_id)}/"
        f"{urllib.parse.quote(filename)}"
    )


def _guess_mime(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in MIME_OVERRIDES:
        return MIME_OVERRIDES[ext]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def _serve_file(req: Request, path: Path, download: bool = False) -> Response:
    size = path.stat().st_size
    mime = _guess_mime(path)
    headers = {"Accept-Ranges": "bytes"}
    if download:
        headers["Content-Disposition"] = _content_disposition_attachment(path.name)

    if req.method == "HEAD":
        resp = Response(b"", status=200, mimetype=mime, headers=headers, direct_passthrough=True)
        resp.headers["Content-Length"] = str(size)
        return resp

    range_header = req.headers.get("Range")
    if range_header and not download:
        m = _RANGE_RE.match(range_header.strip())
        if m:
            s_raw, e_raw = m.group(1), m.group(2)
            start = int(s_raw) if s_raw else 0
            end = int(e_raw) if e_raw else size - 1
            if not s_raw and e_raw:
                start = max(0, size - int(e_raw))
                end = size - 1
            end = min(end, size - 1)
            if 0 <= start <= end < size:
                length = end - start + 1
                with path.open("rb") as f:
                    f.seek(start)
                    chunk = f.read(length)
                headers["Content-Range"] = f"bytes {start}-{end}/{size}"
                headers["Content-Length"] = str(length)
                return Response(chunk, status=206, mimetype=mime, headers=headers)
            headers["Content-Range"] = f"bytes */{size}"
            return Response(status=416, headers=headers)

    # Stream large files (>4 MB) in 256 KB chunks to avoid loading multi-GB assets into RAM;
    # small files return bytes directly so file handles close deterministically on Windows.
    if size <= 4 * 1024 * 1024:
        data = path.read_bytes()
        headers["Content-Length"] = str(len(data))
        return Response(data, status=200, mimetype=mime, headers=headers)

    def _stream_file():
        with path.open("rb") as f:
            while True:
                chunk = f.read(262144)
                if not chunk:
                    break
                yield chunk

    headers["Content-Length"] = str(size)
    return Response(_stream_file(), status=200, mimetype=mime, headers=headers, direct_passthrough=True)


def _json_response(payload: dict, status: int = 200) -> Response:
    return Response(
        json.dumps(payload, ensure_ascii=False),
        status=status,
        mimetype="application/json; charset=utf-8",
    )


def _variant_file_url(song_id: str, variant_key: str, filename: str) -> str:
    return (
        f"/files/variants/{urllib.parse.quote(song_id)}/"
        f"{urllib.parse.quote(variant_key)}/"
        f"{urllib.parse.quote(filename)}"
    )


def _variant_urls(song_id: str, variant_key: str, vdir: Path) -> dict[str, str]:
    mapping = {
        "piano_pdf": f"{song_id}.piano.pdf",
        "piano_wav": f"{song_id}.piano.wav",
        "compare_wav": f"{song_id}.compare.wav",
        "piano_musicxml": f"{song_id}.piano.musicxml",
        "piano_mid": f"{song_id}.piano.mid",
        "proofread_md": "proofread.md",
    }
    return {k: _variant_file_url(song_id, variant_key, fn) for k, fn in mapping.items() if (vdir / fn).is_file()}


def _build_variant_entry(song_id: str, variant_key: str, rep: dict, vdir: Path) -> dict:
    return {
        "variant_key": variant_key,
        "profile": rep.get("profile"),
        "key_mode": rep.get("key_mode"),
        "fingering": bool(rep.get("fingering")),
        "key": rep.get("key"),
        "original_key": rep.get("original_key") or rep.get("key"),
        "transpose_semitones": int(rep.get("transpose_semitones") or 0),
        "meter": rep.get("meter"),
        "bpm": rep.get("bpm"),
        "solo_source": rep.get("solo_source"),
        "notes_lh": rep.get("notes_lh"),
        "notes_rh": rep.get("notes_rh"),
        "violations_count": len(rep.get("violations", [])),
        "roundtrip_ok": bool(rep.get("roundtrip", {}).get("piano", {}).get("ok")),
        "pdf_pages": rep.get("outputs", {}).get("piano_pdf", {}).get("pages"),
        "compare_skipped": rep.get("outputs", {}).get("compare_wav", {}).get("skipped"),
        "aliased_track_a": bool(rep.get("aliased_track_a")),
        "urls": _variant_urls(song_id, variant_key, vdir),
    }


def _stem_file_url(song_id: str, filename: str, shift_tag: str | None = None) -> str:
    if shift_tag:
        return (
            f"/files/stems/{urllib.parse.quote(song_id)}/"
            f"{urllib.parse.quote(shift_tag)}/{urllib.parse.quote(filename)}"
        )
    return f"/files/stems/{urllib.parse.quote(song_id)}/{urllib.parse.quote(filename)}"


_SHIFTED_STEM_ALLOWED_FILENAMES = frozenset({"vocals.mp3", "piano.mp3", "band.mp3"})


def _safe_stem_path(
    song_id: str,
    filename: str,
    results_root: Path,
    shift_tag: str | None = None,
) -> Path | None:
    if shift_tag is not None:
        from pianosheet.piano_sep import SHIFT_TAG_RE

        if not _is_valid_segment(song_id) or not SHIFT_TAG_RE.fullmatch(shift_tag):
            return None
        if filename not in _SHIFTED_STEM_ALLOWED_FILENAMES:
            return None
        base = (results_root / "v2-track-a").resolve()
        target = (base / song_id / "stems" / shift_tag / filename).resolve()
    else:
        for seg in (song_id, filename):
            if not seg or "\x00" in seg or "/" in seg or "\\" in seg or ".." in seg:
                return None
        base = (results_root / "v2-track-a").resolve()
        target = (base / song_id / "stems" / filename).resolve()
    try:
        if not target.is_relative_to(base):
            return None
    except AttributeError:
        if str(base) not in str(target):
            return None
    return target if target.is_file() else None


def _scan_song_stems(song_id: str, results_root: Path) -> dict | None:
    from pianosheet.piano_sep import parse_shift_tag

    stems_dir = results_root / "v2-track-a" / song_id / "stems"
    meta_path = stems_dir / "stems.json"
    if not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    urls: dict[str, str] = {}
    for key, fn in (
        ("vocals", "vocals.mp3"),
        ("piano", "piano.mp3"),
        ("band", "band.mp3"),
        ("no_piano", "no_piano.mp3"),
        ("no_vocals", "no_vocals.mp3"),
    ):
        if (stems_dir / fn).is_file():
            urls[key] = _stem_file_url(song_id, fn)
    if "vocals" not in urls or "piano" not in urls:
        return None

    shifted: dict[str, dict] = {}
    for sub in sorted(p for p in stems_dir.iterdir() if p.is_dir()):
        st_val = parse_shift_tag(sub.name)
        if st_val is None:
            continue
        smeta_p = sub / "meta.json"
        if not smeta_p.is_file():
            continue
        try:
            smeta = json.loads(smeta_p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        s_urls: dict[str, str] = {}
        for key, fn in (("vocals", "vocals.mp3"), ("piano", "piano.mp3"), ("band", "band.mp3")):
            if (sub / fn).is_file():
                s_urls[key] = _stem_file_url(song_id, fn, shift_tag=sub.name)
        if "vocals" in s_urls and "piano" in s_urls:
            shifted[str(st_val)] = {
                "semitones": st_val,
                "duration_s": float(smeta.get("duration_s") or meta.get("duration_s") or 0.0),
                "has_band": bool(smeta.get("has_band", "band" in s_urls)),
                "urls": s_urls,
            }

    return {
        "mode": meta.get("mode", "piano"),
        "duration_s": float(meta.get("duration_s") or 0.0),
        "has_band": bool(meta.get("has_band", "band" in urls)),
        "urls": urls,
        "shifted": shifted,
    }


def _lyrics_pdf_url(song_id: str, filename: str) -> str:
    return f"/files/lyrics-pdf/{urllib.parse.quote(song_id)}/{urllib.parse.quote(filename)}"


def _safe_lyrics_pdf_path(song_id: str, filename: str, results_root: Path) -> Path | None:
    if not _is_valid_segment(song_id) or not _is_valid_segment(filename):
        return None
    base = (results_root / "v2-lyrics" / song_id / "pdf_cache").resolve()
    target = (base / filename).resolve()
    try:
        if not target.is_relative_to(base):
            return None
    except AttributeError:
        if str(base) not in str(target):
            return None
    return target if target.is_file() else None


def _prune_old_lyrics_pdfs(pdf_cache_dir: Path, cache_prefix: str, keep_rev: int, keep_filename: str | None = None) -> None:
    if not pdf_cache_dir.is_dir():
        return
    pattern = re.compile(rf"^{re.escape(cache_prefix)}_r(\d+)(?:_s[0-9a-f]+)?_l1\.pdf$")
    for entry in pdf_cache_dir.iterdir():
        if not entry.is_file():
            continue
        m = pattern.match(entry.name)
        if not m:
            continue
        rev = int(m.group(1))
        if rev < keep_rev or (keep_filename and rev == keep_rev and entry.name != keep_filename):
            try:
                entry.unlink()
            except OSError:
                pass


def _resolve_lyrics_pdf_target(
    song_id: str,
    target: str,
    variant_key: str | None,
    results_root: Path,
) -> tuple[Path, str, dict | None, str | None, str] | None:
    """Resolve (xml_path, view_kind, sync_map, solo_source, cache_prefix) for lyric PDF export."""
    if target == "b_leadsheet":
        xml_path = _safe_result_path("track-b", song_id, f"{song_id}.leadsheet.musicxml", results_root)
        if xml_path is None:
            return None
        smap = load_or_synthesize_sync_map("track-b", song_id, results_root)
        return xml_path, "b_leadsheet", smap, None, "b_leadsheet"
    if target == "b_piano":
        xml_path = _safe_result_path("track-b", song_id, f"{song_id}.piano.musicxml", results_root)
        if xml_path is None:
            return None
        smap = load_or_synthesize_sync_map("track-b", song_id, results_root)
        return xml_path, "b_piano", smap, None, "b_piano"
    if target == "a_piano":
        xml_path = _safe_result_path("track-a", song_id, f"{song_id}.piano.musicxml", results_root)
        if xml_path is None:
            return None
        smap = load_or_synthesize_sync_map("track-a", song_id, results_root)
        return xml_path, "a_piano", smap, None, "a_piano"
    if target in {"variant", "variant_piano", "variant_solo", "accomp"} and variant_key and _is_valid_segment(variant_key):
        xml_path = _safe_variant_path(song_id, variant_key, f"{song_id}.piano.musicxml", results_root)
        if xml_path is None:
            return None
        solo_source = _read_variant_solo_source(song_id, variant_key, results_root)
        view_kind, eff_solo = _resolve_xml_view_kind(
            "variants",
            xml_path.name,
            variant_key=variant_key,
            solo_source=solo_source,
        )
        if view_kind is None:
            view_kind = "variant_solo" if target == "variant_solo" else "accomp"
            eff_solo = solo_source if view_kind == "variant_solo" else None
        smap = _read_variant_sync_map(song_id, variant_key, results_root)
        safe_vkey = re.sub(r"[^A-Za-z0-9_-]+", "_", variant_key)
        return xml_path, view_kind, smap, eff_solo, f"variant_{safe_vkey}"
    return None


def _content_disposition_attachment(filename: str) -> str:
    ascii_fallback = filename.encode("ascii", "replace").decode("ascii").replace('"', "_")
    utf8_quoted = urllib.parse.quote(filename, safe="")
    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{utf8_quoted}"


def _serve_musicxml_with_optional_lyrics(
    req: Request,
    target: Path,
    track_key: str,
    song_id: str,
    filename: str,
    results_root: Path,
    download: bool = False,
    variant_key: str | None = None,
) -> Response:
    if filename.lower().endswith(".musicxml") and req.args.get("lyrics") == "1":
        injected = inject_lyrics_for_score(
            target.read_bytes(),
            track_key,
            filename,
            song_id,
            results_root,
            variant_key=variant_key,
        )
        if injected is not None:
            headers = {"Cache-Control": "no-cache", "Content-Length": str(len(injected))}
            if download:
                headers["Content-Disposition"] = _content_disposition_attachment(filename)
            return Response(
                injected,
                status=200,
                mimetype="application/xml; charset=utf-8",
                headers=headers,
            )
    return _serve_file(req, target, download=download)


def delete_song_results(song_id: str, results_root: Path, uploads_root: Path) -> list[str]:
    """Delete a song's generated results and uploaded copy safely (never touches audio/)."""
    if not song_id or "\x00" in song_id or "/" in song_id or "\\" in song_id or ".." in song_id:
        raise ValueError(f"Invalid song_id: {song_id!r}")

    removed: list[str] = []
    for subdir in ("v2-track-a", "v2-track-b", "v2-variants", "v2-lyrics"):
        base = (results_root / subdir).resolve()
        target = (base / song_id).resolve()
        try:
            if not target.is_relative_to(base):
                raise ValueError(f"Unsafe target path: {target}")
        except AttributeError:
            if str(base) not in str(target):
                raise ValueError(f"Unsafe target path: {target}")
        if target.is_dir():
            shutil.rmtree(target)
            removed.append(f"{subdir}/{song_id}")

    u_base = uploads_root.resolve()
    for ext in ALLOWED_AUDIO_EXTS:
        cand = (u_base / f"{song_id}{ext}").resolve()
        try:
            if not cand.is_relative_to(u_base):
                raise ValueError(f"Unsafe upload path: {cand}")
        except AttributeError:
            if str(u_base) not in str(cand):
                raise ValueError(f"Unsafe upload path: {cand}")
        if cand.is_file():
            cand.unlink()
            removed.append(f"uploads/{song_id}{ext}")

    p_base = (results_root / "v2-packs").resolve()
    for pack_fn in (f"{song_id}.pianosheet.zip", f"{song_id}.pianosheet.meta.json"):
        cand = (p_base / pack_fn).resolve()
        try:
            if not cand.is_relative_to(p_base):
                raise ValueError(f"Unsafe pack path: {cand}")
        except AttributeError:
            if str(p_base) not in str(cand):
                raise ValueError(f"Unsafe pack path: {cand}")
        if cand.is_file():
            cand.unlink()
            removed.append(f"v2-packs/{pack_fn}")
    return removed


def _existing_urls(track_key: str, song_dir: Path, mapping: dict[str, str]) -> dict[str, str]:
    sid = song_dir.name
    out: dict[str, str] = {}
    for key, fname in mapping.items():
        if (song_dir / fname).is_file():
            out[key] = _file_url(track_key, sid, fname)
    return out


def scan_songs(results_root: Path) -> list[dict]:
    """Scan results/v2-track-a, results/v2-track-b, and cached results/v2-variants."""
    merged: dict[str, dict] = {}
    raw_reports: dict[str, dict[str, dict | None]] = {}

    for track_key, subdir in TRACK_DIR_MAP.items():
        base = results_root / subdir
        if not base.is_dir():
            continue
        for song_dir in sorted(p for p in base.iterdir() if p.is_dir()):
            rep_path = song_dir / "report.json"
            if not rep_path.is_file():
                continue
            try:
                rep = json.loads(rep_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(rep, dict):
                continue
            sid = song_dir.name
            mtime = rep_path.stat().st_mtime
            sort_ts = _safe_sort_ts(rep.get("sort_ts"), mtime)
            raw_reports.setdefault(sid, {"track-a": None, "track-b": None})[track_key] = rep
            entry = merged.setdefault(
                sid,
                {
                    "song_id": sid,
                    "title": sid,
                    "updated_ts": sort_ts,
                    "track_a": None,
                    "track_b": None,
                    "has_track_a": False,
                    "has_track_b": False,
                    "variants": {},
                },
            )
            if sort_ts > entry["updated_ts"]:
                entry["updated_ts"] = sort_ts

            if track_key == "track-a":
                urls = _existing_urls(
                    "track-a",
                    song_dir,
                    {
                        "piano_pdf": f"{sid}.piano.pdf",
                        "piano_wav": f"{sid}.piano.wav",
                        "compare_wav": f"{sid}.compare.wav",
                        "piano_musicxml": f"{sid}.piano.musicxml",
                        "piano_mid": f"{sid}.piano.mid",
                        "raw_mid": "raw_transkun.mid",
                        "proofread_md": "proofread.md",
                    },
                )
                viol_a = rep.get("violations")
                rt_a = rep.get("roundtrip") if isinstance(rep.get("roundtrip"), dict) else {}
                sep_a = rep.get("separation") if isinstance(rep.get("separation"), dict) else {}
                hs_a = rep.get("hand_split") if isinstance(rep.get("hand_split"), dict) else {}
                out_a = rep.get("outputs") if isinstance(rep.get("outputs"), dict) else {}
                entry["track_a"] = {
                    "key": rep.get("key"),
                    "bpm": rep.get("bpm"),
                    "meter": rep.get("meter"),
                    "violations_count": len(viol_a) if isinstance(viol_a, list) else 0,
                    "roundtrip_ok": bool(
                        isinstance(rt_a.get("piano"), dict) and rt_a["piano"].get("ok")
                    ),
                    "rms_ratio": sep_a.get("rms_ratio"),
                    "sep_mode": sep_a.get("mode"),
                    "grid_source": rep.get("grid_source"),
                    "notes_lh": hs_a.get("lh_notes"),
                    "notes_rh": hs_a.get("rh_notes"),
                    "pdf_pages": out_a.get("piano_pdf", {}).get("pages") if isinstance(out_a.get("piano_pdf"), dict) else None,
                    "urls": urls,
                }
            else:
                urls = _existing_urls(
                    "track-b",
                    song_dir,
                    {
                        "leadsheet_pdf": f"{sid}.leadsheet.pdf",
                        "piano_pdf": f"{sid}.piano.pdf",
                        "piano_wav": f"{sid}.piano.wav",
                        "compare_wav": f"{sid}.compare.wav",
                        "leadsheet_musicxml": f"{sid}.leadsheet.musicxml",
                        "leadsheet_mid": f"{sid}.leadsheet.mid",
                        "piano_musicxml": f"{sid}.piano.musicxml",
                        "piano_mid": f"{sid}.piano.mid",
                        "proofread_md": "proofread.md",
                    },
                )
                viol_b = rep.get("violations")
                rt_b = rep.get("roundtrip") if isinstance(rep.get("roundtrip"), dict) else {}
                out_b = rep.get("outputs") if isinstance(rep.get("outputs"), dict) else {}
                entry["track_b"] = {
                    "key": rep.get("key"),
                    "bpm": rep.get("bpm"),
                    "meter": rep.get("meter"),
                    "violations_count": len(viol_b) if isinstance(viol_b, list) else 0,
                    "roundtrip_ok": bool(
                        isinstance(rt_b.get("leadsheet"), dict)
                        and rt_b["leadsheet"].get("ok")
                        and isinstance(rt_b.get("piano"), dict)
                        and rt_b["piano"].get("ok")
                    ),
                    "vocal_octave_shift": rep.get("vocal_octave_shift", 0),
                    "n_slash_chords": rep.get("n_slash_chords", 0),
                    "sections": rep.get("sections", []) if isinstance(rep.get("sections"), list) else [],
                    "pdf_pages": out_b.get("piano_pdf", {}).get("pages") if isinstance(out_b.get("piano_pdf"), dict) else None,
                    "leadsheet_pages": out_b.get("leadsheet_pdf", {}).get("pages") if isinstance(out_b.get("leadsheet_pdf"), dict) else None,
                    "urls": urls,
                }
                entry["has_track_b"] = True

    # Attach cached beginner/transposed/fingered variants (skip stale/invalid solo_* & dotdirs)
    from pianosheet.simplify import is_variant_cache_valid

    v_root = results_root / "v2-variants"
    if v_root.is_dir():
        for song_dir in sorted(p for p in v_root.iterdir() if p.is_dir() and not p.name.startswith(".")):
            sid = song_dir.name
            if sid not in merged:
                continue
            for vdir in sorted(p for p in song_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
                rep_p = vdir / "report.json"
                if not rep_p.is_file():
                    continue
                try:
                    rep = json.loads(rep_p.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if not is_variant_cache_valid(str(rep.get("profile") or ""), rep):
                    continue
                vkey = vdir.name
                merged[sid]["variants"][vkey] = _build_variant_entry(sid, vkey, rep, vdir)

    from pianosheet.lyrics_align import load_lyrics

    for entry in merged.values():
        sid = entry["song_id"]
        reps = raw_reports.get(sid, {})
        entry["title"] = resolve_song_display_title(sid, reps.get("track-a"), reps.get("track-b"))
        entry["has_track_a"] = entry["track_a"] is not None
        entry["has_track_b"] = entry["track_b"] is not None
        entry["stems"] = _scan_song_stems(entry["song_id"], results_root)
        try:
            lyr = load_lyrics(entry["song_id"], results_root)
        except Exception:
            lyr = None
        if lyr is not None:
            entry["has_lyrics"] = True
            entry["lyrics_revision"] = lyr.get("revision")
            entry["lyrics_grid_source"] = lyr.get("grid_source") or lyr.get("mode")
        else:
            entry["has_lyrics"] = False
            entry["lyrics_revision"] = None
            entry["lyrics_grid_source"] = None

    songs = list(merged.values())
    songs.sort(key=lambda s: (-s["updated_ts"], s["song_id"].lower()))
    return songs


def _default_pipeline_runner(job: dict, results_root: Path, log_cb: Callable[[str], None]) -> None:
    """Real GPU execution of Track B / Track A (single-worker serialized)."""
    from pianosheet import track_a, track_b

    song_id = job["song_id"]
    user_title = job["title"] or None
    audio_path = Path(job["audio_path"])
    mode = job["mode"]
    sep_mode = job["sep_mode"]
    vocal_octave = job["vocal_octave"]
    force = bool(job["force"])

    ss2_dir = results_root / "v2-track-b" / song_id / "ss2"
    out_b = results_root / "v2-track-b"
    out_a = results_root / "v2-track-a"

    # Preserve custom_title & sort_ts across force=True re-runs when user didn't enter a new title
    preserved_meta: dict | None = None
    if user_title is None:
        for rp in (out_b / song_id / "report.json", out_a / song_id / "report.json"):
            if rp.is_file():
                try:
                    existing_rep = json.loads(rp.read_text(encoding="utf-8"))
                    if existing_rep.get("custom_title") is True and existing_rep.get("title"):
                        preserved_meta = {
                            "title": str(existing_rep["title"]),
                            "custom_title": True,
                            "title_updated_at": existing_rep.get("title_updated_at"),
                            "sort_ts": existing_rep.get("sort_ts"),
                        }
                        break
                except (OSError, json.JSONDecodeError):
                    pass

    title = user_title or (preserved_meta["title"] if preserved_meta else audio_path.stem)

    if mode in {"both", "track_b"}:
        log_cb("執行 Track B（SheetSage2 → Lead Sheet / Piano-Vocal PDF + WAV）...")
        rep_b = track_b.process_song(
            song_id=song_id,
            title=title,
            audio_path=audio_path,
            ss2_dir=ss2_dir,
            out_dir=out_b,
            vocal_octave_shift=vocal_octave,
            no_pdf=False,
            no_wav=False,
            force=force,
        )
        log_cb(
            f"Track B 完成：{rep_b['key']} · {rep_b['meter']} · BPM {rep_b['bpm']} · "
            f"viol={len(rep_b['violations'])}"
        )

    if mode in {"both", "track_a"}:
        use_ss2 = (
            ss2_dir
            if (ss2_dir / "events.json").is_file() and (ss2_dir / "playback.json").is_file()
            else None
        )
        if mode == "track_a" and sep_mode == "none":
            use_ss2 = None
        src_note = "複用 SheetSage2 拍網/調性/和弦" if use_ss2 else "使用 Beat This! + K-S 調性估計"
        log_cb(f"執行 Track A（分離={sep_mode} → Transkun V2 → DP 兩手分譜，{src_note}）...")
        rep_a = track_a.process_song(
            song_id=song_id,
            title=f"{title or song_id} — Piano" if mode == "both" else title,
            audio_path=audio_path,
            sep_mode=sep_mode,
            ss2_dir=use_ss2,
            stage0_json=None,
            out_dir=out_a,
            min_velocity=20,
            device="auto",
            no_pdf=False,
            no_wav=False,
            force=force,
        )
        log_cb(
            f"Track A 完成：{rep_a['key']} · {rep_a['meter']} · BPM {rep_a['bpm']} · "
            f"rms_ratio={rep_a['separation'].get('rms_ratio')} · viol={len(rep_a['violations'])}"
        )

    if preserved_meta:
        for rp in (out_b / song_id / "report.json", out_a / song_id / "report.json"):
            if rp.is_file():
                try:
                    data = json.loads(rp.read_text(encoding="utf-8"))
                    data["title"] = preserved_meta["title"]
                    data["custom_title"] = True
                    if preserved_meta.get("title_updated_at") is not None:
                        data["title_updated_at"] = preserved_meta["title_updated_at"]
                    if preserved_meta.get("sort_ts") is not None:
                        data["sort_ts"] = preserved_meta["sort_ts"]
                    tmp_p = rp.with_name(f".{rp.name}.tmp")
                    tmp_p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                    os.replace(tmp_p, rp)
                except (OSError, json.JSONDecodeError):
                    pass


def _lyrics_pdf_cache_filename(
    cache_prefix: str,
    revision: int,
    xml_path: Path,
    sync_map: dict | None = None,
    solo_meta: dict | None = None,
) -> str:
    """Delegate to shared fingerprinted cache filename builder in score_assets."""
    from pianosheet.score_assets import lyrics_pdf_cache_filename

    return lyrics_pdf_cache_filename(cache_prefix, revision, xml_path, sync_map=sync_map, solo_meta=solo_meta)


def render_cached_lyrics_pdf(
    song_id: str,
    target: str,
    variant_key: str | None,
    results_root: Path,
    *,
    lyrics_data: dict | None = None,
    pdf_renderer: Callable | None = None,
    xml_path: Path | None = None,
    view_kind: str | None = None,
    sync_map: dict | None = None,
    solo_source: str | None = None,
    cache_prefix: str | None = None,
    cache_filename: str | None = None,
    revision: int | None = None,
) -> Path:
    """Render and atomically cache a lyrics-injected PDF for a song score view."""
    from pianosheet.lyrics_align import load_lyrics
    from pianosheet.lyrics_xml import inject_lyrics_into_musicxml
    from pianosheet.score_assets import _read_variant_lyrics_meta

    if lyrics_data is None:
        lyrics_data = load_lyrics(song_id, results_root)
    if not lyrics_data:
        raise ValueError(f"找不到 {song_id} 的歌詞快照資料")

    if xml_path is None or view_kind is None or cache_prefix is None:
        resolved = _resolve_lyrics_pdf_target(song_id, target, variant_key, results_root)
        if resolved is None:
            raise FileNotFoundError(f"找不到 {song_id} ({target}) 對應的 MusicXML 樂譜檔案")
        xml_path, view_kind, sync_map, solo_source, cache_prefix = resolved

    solo_meta: dict = {}
    if view_kind == "variant_solo" and variant_key:
        solo_meta = _read_variant_lyrics_meta(song_id, variant_key, results_root)
        if solo_source and "solo_source" not in solo_meta:
            solo_meta["solo_source"] = solo_source
    elif solo_source:
        solo_meta = {"solo_source": solo_source}

    rev = int(revision if revision is not None else (lyrics_data.get("revision") or 1))
    fname = cache_filename or _lyrics_pdf_cache_filename(cache_prefix, rev, Path(xml_path), sync_map, solo_meta=solo_meta or None)
    pdf_cache_dir = results_root / "v2-lyrics" / song_id / "pdf_cache"
    pdf_cache_dir.mkdir(parents=True, exist_ok=True)
    final_pdf = pdf_cache_dir / fname
    if final_pdf.is_file() and final_pdf.stat().st_size > 0:
        return final_pdf

    xml_bytes = Path(xml_path).read_bytes()
    v_bars = set(solo_meta["vocal_bars"]) if "vocal_bars" in solo_meta else None
    a_slots = set(solo_meta["lyric_anchor_slots"]) if "lyric_anchor_slots" in solo_meta else None
    c_map = solo_meta.get("lyric_coalesce_map") if "lyric_coalesce_map" in solo_meta else None
    injected = inject_lyrics_into_musicxml(
        xml_bytes,
        lyrics_data,
        view_kind,
        sync_map=sync_map,
        solo_source=solo_meta.get("solo_source", solo_source),
        vocal_bars=v_bars,
        lyric_anchor_slots=a_slots,
        lyric_coalesce_map=c_map,
    )
    tmp_pdf = pdf_cache_dir / f".{fname}.{uuid.uuid4().hex[:8]}.tmp.pdf"
    moved = False

    if pdf_renderer is None:
        from pianosheet.audio_render import render_pdf

        pdf_renderer = render_pdf

    style_p = LYRICS_CJK_STYLE_PATH if LYRICS_CJK_STYLE_PATH.is_file() else None
    try:
        with tempfile.TemporaryDirectory() as td:
            tmp_xml = Path(td) / f"{song_id}.lyrics.musicxml"
            tmp_xml.write_bytes(injected)
            res = pdf_renderer(tmp_xml, tmp_pdf, timeout_s=300, style_path=style_p)
        if isinstance(res, dict) and res.get("ok") is False:
            raise RuntimeError(f"PDF 匯出失敗：{res.get('error') or res}")
        if isinstance(res, dict) and res.get("skipped"):
            raise RuntimeError(f"PDF 匯出已跳過：{res['skipped']}")
        if not tmp_pdf.is_file():
            raise RuntimeError("PDF 匯出失敗：未產生檔案")
        os.replace(tmp_pdf, final_pdf)
        moved = True
    finally:
        if not moved and tmp_pdf.exists():
            try:
                tmp_pdf.unlink()
            except OSError:
                pass
    _prune_old_lyrics_pdfs(pdf_cache_dir, cache_prefix, rev, keep_filename=fname)
    return final_pdf


class JobManager:
    """Thread-safe single-worker FIFO queue protecting RTX 5070 Ti VRAM from parallel jobs."""

    def __init__(
        self,
        results_root: Path,
        runner: Callable | None = None,
        uploads_root: Path | None = None,
        youtube_downloader: Callable | None = None,
        stems_runner: Callable | None = None,
        lyrics_aligner: Callable | None = None,
        lyrics_pdf_renderer: Callable | None = None,
    ) -> None:
        self.results_root = results_root
        self.uploads_root = uploads_root or (results_root / "ui-uploads")
        self.runner = runner or _default_pipeline_runner
        self.youtube_downloader = youtube_downloader
        self.stems_runner = stems_runner
        self.lyrics_aligner = lyrics_aligner
        self.lyrics_pdf_renderer = lyrics_pdf_renderer
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}
        self._order: list[str] = []
        self._queue: queue.Queue[str] = queue.Queue()
        self._worker = threading.Thread(target=self._loop, daemon=True, name="pianosheet-gpu-worker")
        self._worker.start()

    def enqueue_lyrics_align(
        self,
        song_id: str,
        raw_text: str,
        source_format: str = "paste",
        language_hint: str = "auto",
        bilingual_mode: str = "auto",
        device: str = "auto",
        preserve_locked: bool = True,
    ) -> dict:
        job_id = uuid.uuid4().hex[:8]
        job = {
            "id": job_id,
            "source_type": "lyrics_align",
            "song_id": song_id,
            "title": song_id,
            "raw_text": raw_text,
            "source_format": source_format,
            "language_hint": language_hint,
            "bilingual_mode": bilingual_mode,
            "device": device,
            "preserve_locked": preserve_locked,
            "mode": "lyrics_align",
            "status": "queued",
            "stage": "排隊等待歌詞對齊",
            "logs": [],
            "error": None,
            "created_ts": time.time(),
            "started_ts": None,
            "finished_ts": None,
            "elapsed_s": 0.0,
        }
        with self._lock:
            self._jobs[job_id] = job
            self._order.insert(0, job_id)
        self._queue.put(job_id)
        return dict(job)

    def enqueue_lyrics_pdf(
        self,
        song_id: str,
        target: str,
        variant_key: str | None,
        xml_path: Path,
        view_kind: str,
        sync_map: dict | None,
        solo_source: str | None,
        cache_prefix: str,
        cache_filename: str,
        revision: int,
        lyrics_data: dict,
    ) -> dict:
        job_id = uuid.uuid4().hex[:8]
        job = {
            "id": job_id,
            "source_type": "lyrics_pdf",
            "song_id": song_id,
            "title": f"{song_id} ({target})",
            "target": target,
            "variant_key": variant_key,
            "xml_path": str(xml_path),
            "view_kind": view_kind,
            "sync_map": copy.deepcopy(sync_map),
            "solo_source": solo_source,
            "cache_prefix": cache_prefix,
            "cache_filename": cache_filename,
            "revision": revision,
            "lyrics_data": copy.deepcopy(lyrics_data),
            "mode": "lyrics_pdf",
            "status": "queued",
            "stage": "排隊等待匯出含歌詞 PDF",
            "logs": [],
            "error": None,
            "created_ts": time.time(),
            "started_ts": None,
            "finished_ts": None,
            "elapsed_s": 0.0,
        }
        with self._lock:
            self._jobs[job_id] = job
            self._order.insert(0, job_id)
        self._queue.put(job_id)
        return dict(job)

    def enqueue_stems(
        self,
        song_id: str,
        title: str,
        audio_path: Path,
        sep_mode: str,
        force: bool,
    ) -> dict:
        job_id = uuid.uuid4().hex[:8]
        job = {
            "id": job_id,
            "source_type": "stems",
            "song_id": song_id,
            "title": title or song_id,
            "audio_path": str(audio_path),
            "filename": audio_path.name,
            "mode": "stems",
            "sep_mode": sep_mode,
            "vocal_octave": "auto",
            "force": force,
            "status": "queued",
            "stage": "排隊等待抽取練習分軌",
            "logs": [],
            "error": None,
            "created_ts": time.time(),
            "started_ts": None,
            "finished_ts": None,
            "elapsed_s": 0.0,
        }
        with self._lock:
            self._jobs[job_id] = job
            self._order.insert(0, job_id)
        self._queue.put(job_id)
        return dict(job)

    def enqueue_youtube(
        self,
        url: str,
        title: str,
        mode: str,
        sep_mode: str,
        vocal_octave: str,
        force: bool,
    ) -> dict:
        job_id = uuid.uuid4().hex[:8]
        job = {
            "id": job_id,
            "source_type": "youtube",
            "youtube_url": url,
            "song_id": "youtube",
            "title": title or url,
            "audio_path": "",
            "filename": url,
            "mode": mode,
            "sep_mode": sep_mode,
            "vocal_octave": vocal_octave,
            "force": force,
            "status": "queued",
            "stage": "排隊等待下載 YouTube 音訊",
            "logs": [],
            "error": None,
            "created_ts": time.time(),
            "started_ts": None,
            "finished_ts": None,
            "elapsed_s": 0.0,
        }
        with self._lock:
            self._jobs[job_id] = job
            self._order.insert(0, job_id)
        self._queue.put(job_id)
        return dict(job)

    def enqueue(
        self,
        song_id: str,
        title: str,
        audio_path: Path,
        mode: str,
        sep_mode: str,
        vocal_octave: str,
        force: bool,
    ) -> dict:
        job_id = uuid.uuid4().hex[:8]
        job = {
            "id": job_id,
            "song_id": song_id,
            "title": title,
            "audio_path": str(audio_path),
            "filename": audio_path.name,
            "mode": mode,
            "sep_mode": sep_mode,
            "vocal_octave": vocal_octave,
            "force": force,
            "status": "queued",
            "stage": "排隊等待中",
            "logs": [],
            "error": None,
            "created_ts": time.time(),
            "started_ts": None,
            "finished_ts": None,
            "elapsed_s": 0.0,
        }
        with self._lock:
            self._jobs[job_id] = job
            self._order.insert(0, job_id)
        self._queue.put(job_id)
        return dict(job)

    def is_song_active(self, song_id: str) -> bool:
        with self._lock:
            return any(
                self._jobs[jid]["song_id"] == song_id
                and self._jobs[jid]["status"] in {"queued", "running"}
                for jid in self._order
            )

    def is_lyrics_align_active(self, song_id: str) -> bool:
        with self._lock:
            return any(
                self._jobs[jid]["song_id"] == song_id
                and self._jobs[jid].get("source_type") == "lyrics_align"
                and self._jobs[jid]["status"] in {"queued", "running"}
                for jid in self._order
            )

    def has_active_job_for_song(self, song_id: str) -> bool:
        with self._lock:
            for j in self._jobs.values():
                if j.get("song_id") == song_id and j.get("status") in {"queued", "running"}:
                    return True
        return False

    def snapshot(self) -> dict:
        now = time.time()
        with self._lock:
            items = []
            busy = False
            for jid in self._order[:30]:
                j = dict(self._jobs[jid])
                j["logs"] = list(j["logs"])
                if j["status"] == "running" and j["started_ts"]:
                    j["elapsed_s"] = round(now - j["started_ts"], 1)
                if j["status"] in {"queued", "running"}:
                    busy = True
                items.append(j)
            return {"busy": busy, "jobs": items}

    def _log(self, job_id: str, msg: str) -> None:
        with self._lock:
            j = self._jobs[job_id]
            j["stage"] = msg
            j["logs"].append(f"[{time.strftime('%H:%M:%S')}] {msg}")
            if len(j["logs"]) > 60:
                j["logs"] = j["logs"][-60:]

    def _loop(self) -> None:
        while True:
            job_id = self._queue.get()
            with self._lock:
                job = dict(self._jobs[job_id])
                self._jobs[job_id]["status"] = "running"
                self._jobs[job_id]["started_ts"] = time.time()
                self._jobs[job_id]["stage"] = "啟動轉換..."
            t0 = time.perf_counter()
            try:
                if job.get("source_type") == "lyrics_align":
                    self._log(job_id, f"對齊歌詞（format={job['source_format']}, lang={job['language_hint']}, device={job['device']}）...")
                    aligner = self.lyrics_aligner
                    if aligner is None:
                        from pianosheet.lyrics_align import align_song_lyrics

                        aligner = align_song_lyrics
                    doc = aligner(
                        song_id=job["song_id"],
                        raw_text=job["raw_text"],
                        results_root=self.results_root,
                        source_format=job["source_format"],
                        language_hint=job["language_hint"],
                        device=job["device"],
                        log_cb=lambda m: self._log(job_id, m),
                        preserve_locked=bool(job.get("preserve_locked", True)),
                        bilingual_mode=str(job.get("bilingual_mode") or "auto"),
                    )
                    self._log(
                        job_id,
                        f"歌詞對齊完成：rev={doc.get('revision')} · {len(doc.get('syllables') or [])} syllables",
                    )
                elif job.get("source_type") == "lyrics_pdf":
                    self._log(job_id, f"匯出含歌詞 PDF（{job['cache_filename']}）...")
                    final_pdf = render_cached_lyrics_pdf(
                        job["song_id"],
                        job.get("target") or "",
                        job.get("variant_key"),
                        self.results_root,
                        lyrics_data=job.get("lyrics_data"),
                        pdf_renderer=self.lyrics_pdf_renderer,
                        xml_path=Path(job["xml_path"]),
                        view_kind=job["view_kind"],
                        sync_map=job.get("sync_map"),
                        solo_source=job.get("solo_source"),
                        cache_prefix=job["cache_prefix"],
                        cache_filename=job["cache_filename"],
                        revision=int(job.get("revision") or 1),
                    )
                    self._log(job_id, f"含歌詞 PDF 匯出完成：{final_pdf.name}")
                elif job.get("source_type") == "stems":
                    self._log(job_id, f"抽取練習分軌（模式={job['sep_mode']}，產生去鋼琴／純人聲／去人聲 MP3）...")
                    sr = self.stems_runner
                    if sr is None:
                        from pianosheet.piano_sep import extract_practice_stems

                        def _default_stems(j: dict, rr: Path, _log: Callable[[str], None]) -> dict:
                            return extract_practice_stems(
                                Path(j["audio_path"]),
                                rr / "v2-track-a" / j["song_id"],
                                sep_mode=j["sep_mode"],
                                force=bool(j.get("force")),
                            )

                        sr = _default_stems
                    meta = sr(job, self.results_root, lambda m: self._log(job_id, m))
                    self._log(
                        job_id,
                        f"練習分軌完成：{', '.join(meta.get('files', [])) if isinstance(meta, dict) else 'OK'}",
                    )
                else:
                    if job.get("source_type") == "youtube":
                        self._log(job_id, "正在解析與下載 YouTube 音訊...")
                        yt_dl = self.youtube_downloader
                        if yt_dl is None:
                            from pianosheet.youtube_dl import download_youtube_audio

                            yt_dl = download_youtube_audio
                        custom_t = job["title"] if job["title"] != job["youtube_url"] else ""
                        dl_sid, dl_title, dl_path = yt_dl(
                            job["youtube_url"],
                            self.uploads_root,
                            custom_title=custom_t,
                            log_cb=lambda m: self._log(job_id, m),
                        )
                        job["song_id"] = dl_sid
                        job["title"] = dl_title
                        job["audio_path"] = str(dl_path)
                        job["filename"] = dl_path.name
                        with self._lock:
                            j = self._jobs[job_id]
                            j["song_id"] = dl_sid
                            j["title"] = dl_title
                            j["audio_path"] = str(dl_path)
                            j["filename"] = dl_path.name
                    self.runner(job, self.results_root, lambda m: self._log(job_id, m))
            except Exception as exc:
                err_txt = f"{type(exc).__name__}: {exc}"
                with self._lock:
                    j = self._jobs[job_id]
                    j["status"] = "error"
                    j["error"] = err_txt
                    j["stage"] = "轉換失敗"
                    j["logs"].append(f"[{time.strftime('%H:%M:%S')}] ERROR: {err_txt}")
                    j["finished_ts"] = time.time()
                    j["elapsed_s"] = round(time.perf_counter() - t0, 1)
            else:
                with self._lock:
                    j = self._jobs[job_id]
                    j["status"] = "done"
                    j["stage"] = "完成"
                    j["finished_ts"] = time.time()
                    j["elapsed_s"] = round(time.perf_counter() - t0, 1)
            finally:
                self._queue.task_done()


def _safe_guide_path(raw_subpath: str, guide_root: Path) -> Path | None:
    """Resolve a /guide/<subpath> safely inside guide_root (blocks traversal & backslashes)."""
    if not raw_subpath or "\x00" in raw_subpath or "\\" in raw_subpath:
        return None
    parts = raw_subpath.split("/")
    for part in parts:
        if not part or part in {".", ".."} or "\x00" in part or "\\" in part:
            return None
    base = guide_root.resolve()
    try:
        candidate = (base / "/".join(parts)).resolve()
    except (OSError, ValueError):
        return None
    if not candidate.is_relative_to(base) or not candidate.is_file():
        return None
    return candidate


_GUIDE_PLACEHOLDER_HTML = """<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>PianoStudio 使用說明尚未建置</title>
  <style>
    body { margin: 0; font-family: "Microsoft JhengHei", "Segoe UI", sans-serif; background: #0f172a; color: #e2e8f0; display: grid; place-items: center; min-height: 100vh; padding: 24px; }
    .card { max-width: 620px; background: #1e293b; border: 1px solid #334155; border-radius: 14px; padding: 28px 32px; line-height: 1.7; }
    h1 { margin: 0 0 12px; font-size: 22px; color: #38bdf8; }
    code { background: #0b1220; padding: 3px 8px; border-radius: 6px; color: #7dd3fc; }
  </style>
</head>
<body>
  <div class="card">
    <h1>📖 PianoStudio 使用說明尚未建置</h1>
    <p>目前還沒有產生 <code>Docs/guide/</code> 裡的說明書與教學影片。</p>
    <p>請在專案目錄執行：</p>
    <p><code>.\\.venv-guide\\Scripts\\python.exe -m tools.guide_builder.cli all --tts clone --video all</code></p>
    <p>完成後重新整理本頁，即可瀏覽圖文手冊並觀看教學影片。</p>
  </div>
</body>
</html>
"""


def _pack_download_url(song_id: str) -> str:
    quoted = urllib.parse.quote(f"{song_id}.pianosheet.zip", safe="")
    return f"/files/packs/{quoted}?download=1"


def _safe_pack_path(filename: str, results_root: Path) -> Path | None:
    if not _is_valid_segment(filename) or not filename.endswith(".pianosheet.zip"):
        return None
    base = (results_root / "v2-packs").resolve()
    target = (base / filename).resolve()
    try:
        if not target.is_relative_to(base):
            return None
    except AttributeError:
        if str(base) not in str(target):
            return None
    return target if target.is_file() else None


def _song_has_any_track(song_id: str, results_root: Path) -> bool:
    return (
        (results_root / "v2-track-a" / song_id / "report.json").is_file()
        or (results_root / "v2-track-b" / song_id / "report.json").is_file()
    )


def _cached_pack_info(song_id: str, results_root: Path, audio_bitrate: str = "160k") -> dict | None:
    try:
        zp = pack_zip_path(song_id, results_root)
        mp = pack_meta_path(song_id, results_root)
    except Exception:
        return None
    if not zp.is_file() or not mp.is_file():
        return None
    try:
        meta = json.loads(mp.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            return None
        fp, _ = compute_pack_fingerprint(song_id, results_root, audio_bitrate=audio_bitrate)
    except Exception:
        return None
    if meta.get("fingerprint") != fp or meta.get("schema_version") != PACK_SCHEMA_VERSION:
        return None
    if not _is_valid_pack_zip(zp):
        return None
    try:
        size_bytes = int(zp.stat().st_size)
    except OSError:
        return None
    return {
        "size_bytes": size_bytes,
        "fingerprint": fp,
        "download_url": _pack_download_url(song_id),
    }


class PackExportManager:
    """Dedicated 1-worker background CPU queue for .pianosheet.zip export (never touches JobManager)."""

    def __init__(
        self,
        results_root: Path,
        exporter: Callable | None = None,
        shift_stems_fn: Callable | None = None,
    ) -> None:
        self.results_root = results_root
        self._exporter = exporter or export_song_pack
        self._shift_stems_fn = shift_stems_fn
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}
        self._queue: queue.Queue[tuple[str, str, bool]] = queue.Queue()
        self._worker = threading.Thread(target=self._loop, daemon=True, name="pianosheet-pack-worker")
        self._worker.start()

    def enqueue_or_get(self, song_id: str, audio_bitrate: str = "160k", force: bool = False) -> tuple[dict, int]:
        with self._lock:
            existing = self._jobs.get(song_id)
            if existing and existing["status"] in {"queued", "running"}:
                return (
                    {
                        "song_id": song_id,
                        "status": existing["status"],
                        "cache_hit": False,
                        "download_url": None,
                        "size_bytes": None,
                        "error": None,
                    },
                    202,
                )

        if not force:
            cached = _cached_pack_info(song_id, self.results_root, audio_bitrate=audio_bitrate)
            if cached is not None:
                return (
                    {
                        "song_id": song_id,
                        "status": "done",
                        "cache_hit": True,
                        "download_url": cached["download_url"],
                        "size_bytes": cached["size_bytes"],
                        "error": None,
                    },
                    200,
                )

        with self._lock:
            existing = self._jobs.get(song_id)
            if existing and existing["status"] in {"queued", "running"}:
                return (
                    {
                        "song_id": song_id,
                        "status": existing["status"],
                        "cache_hit": False,
                        "download_url": None,
                        "size_bytes": None,
                        "error": None,
                    },
                    202,
                )
            self._jobs[song_id] = {
                "song_id": song_id,
                "status": "queued",
                "stage": "排隊等待匯出離線包",
                "download_url": None,
                "size_bytes": None,
                "error": None,
            }
        self._queue.put((song_id, audio_bitrate, force))
        return (
            {
                "song_id": song_id,
                "status": "queued",
                "cache_hit": False,
                "download_url": None,
                "size_bytes": None,
                "error": None,
            },
            202,
        )

    def get_status(self, song_id: str, audio_bitrate: str = "160k") -> dict:
        with self._lock:
            job = self._jobs.get(song_id)
            if job is not None:
                if job["status"] in {"queued", "running"}:
                    return {
                        "song_id": song_id,
                        "status": job["status"],
                        "stage": job["stage"],
                        "download_url": None,
                        "size_bytes": None,
                        "error": None,
                    }
                if job["status"] == "error":
                    return {
                        "song_id": song_id,
                        "status": "error",
                        "stage": job["stage"],
                        "download_url": None,
                        "size_bytes": None,
                        "error": job["error"],
                    }

        cached = _cached_pack_info(song_id, self.results_root, audio_bitrate=audio_bitrate)
        if cached is not None:
            return {
                "song_id": song_id,
                "status": "done",
                "stage": "完成",
                "download_url": cached["download_url"],
                "size_bytes": cached["size_bytes"],
                "error": None,
            }

        return {
            "song_id": song_id,
            "status": "idle",
            "stage": "",
            "download_url": None,
            "size_bytes": None,
            "error": None,
        }

    def is_song_active(self, song_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(song_id)
            return bool(job and job.get("status") in {"queued", "running"})

    def _set_stage(self, song_id: str, msg: str) -> None:
        with self._lock:
            job = self._jobs.get(song_id)
            if job is not None:
                job["stage"] = msg

    def _loop(self) -> None:
        while True:
            song_id, audio_bitrate, force = self._queue.get()
            with self._lock:
                job = self._jobs.get(song_id)
                if job is not None:
                    job["status"] = "running"
                    job["stage"] = "正在打包離線資源..."
            try:
                from pianosheet.song_pack import ensure_white_key_shifted_stems

                with get_song_op_lock(song_id):
                    ensure_white_key_shifted_stems(
                        song_id,
                        self.results_root,
                        include_white_key=False,
                        shift_stems_fn=self._shift_stems_fn,
                        audio_bitrate=audio_bitrate,
                        log_cb=lambda m, sid=song_id: self._set_stage(sid, m),
                    )
                    res = self._exporter(
                        song_id=song_id,
                        results_root=self.results_root,
                        out_zip_path=None,
                        audio_bitrate=audio_bitrate,
                        force=force,
                        log_cb=lambda m, sid=song_id: self._set_stage(sid, m),
                    )
                size_bytes: int | None = None
                if isinstance(res, dict):
                    raw_sz = res.get("zip_bytes")
                    if raw_sz is None:
                        raw_sz = res.get("size_bytes")
                    if raw_sz is not None:
                        size_bytes = int(raw_sz)
                if size_bytes is None:
                    zp = pack_zip_path(song_id, self.results_root)
                    if zp.is_file():
                        size_bytes = int(zp.stat().st_size)
                with self._lock:
                    job = self._jobs.get(song_id)
                    if job is not None:
                        job["status"] = "done"
                        job["stage"] = "完成"
                        job["download_url"] = _pack_download_url(song_id)
                        job["size_bytes"] = size_bytes
                        job["error"] = None
            except Exception as exc:
                err_txt = f"{type(exc).__name__}: {exc}"
                with self._lock:
                    job = self._jobs.get(song_id)
                    if job is not None:
                        job["status"] = "error"
                        job["stage"] = "匯出失敗"
                        job["error"] = err_txt
                        job["download_url"] = None
                        job["size_bytes"] = None
            finally:
                self._queue.task_done()


def _safe_sort_ts(val: object, fallback: float) -> float:
    if val is None:
        return fallback
    try:
        parsed = float(val)
    except (TypeError, ValueError):
        return fallback
    return parsed if math.isfinite(parsed) else fallback


def _is_trusted_host(req: Request) -> bool:
    """Allow only loopback Host headers to mitigate browser DNS rebinding on /api/*."""
    raw_host = (req.host or "").strip().lower()
    if raw_host.startswith("["):
        end_idx = raw_host.find("]")
        host_only = raw_host[: end_idx + 1] if end_idx != -1 else raw_host
    else:
        host_only = raw_host.split(":", 1)[0]
    return host_only in {"127.0.0.1", "localhost", "[::1]"}


def _is_trusted_api_client(req: Request) -> bool:
    """Require loopback Host header and loopback REMOTE_ADDR when present."""
    if not _is_trusted_host(req):
        return False
    remote = (req.remote_addr or "").strip()
    if remote and remote not in {"127.0.0.1", "::1", "::ffff:127.0.0.1"}:
        return False
    return True


def _is_trusted_origin(req: Request) -> bool:
    """Reject cross-site state-changing requests via Sec-Fetch-Site and Origin headers."""
    sfs = (req.headers.get("Sec-Fetch-Site") or "").strip().lower()
    if sfs and sfs not in {"same-origin", "none"}:
        return False
    origin = (req.headers.get("Origin") or "").strip()
    if origin:
        parsed = urllib.parse.urlparse(origin)
        if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() != (req.host or "").strip().lower():
            return False
    return True


def _is_trusted_local_control(req: Request) -> bool:
    """Enforce loopback REMOTE_ADDR and trusted Host header (blocks DNS rebinding)."""
    if (req.remote_addr or "").strip() not in {"127.0.0.1", "::1"}:
        return False
    return _is_trusted_host(req)


def _nonblocking_health_payload() -> dict[str, object]:
    """Return /api/health payload without ever importing torch or blocking."""
    resolved = os.environ.get("PIANOSHEET_RESOLVED_DEVICE", "").strip().lower()
    if resolved in {"cuda", "cpu"}:
        hw = get_hardware_info()
    else:
        offline_mode = os.environ.get("HF_HUB_OFFLINE", "").strip() == "1"
        hw = {"device": "probing", "gpu_name": None, "offline_mode": offline_mode}
    return {"ok": True, "version": APP_VERSION, **hw}


def create_app(
    results_root: Path | None = None,
    uploads_root: Path | None = None,
    guide_root: Path | None = None,
    runner: Callable | None = None,
    variant_runner: Callable | None = None,
    youtube_downloader: Callable | None = None,
    stems_runner: Callable | None = None,
    stems_shifter: Callable | None = None,
    lyrics_aligner: Callable | None = None,
    lyrics_pdf_renderer: Callable | None = None,
    pack_exporter: Callable | None = None,
) -> Callable:
    """Create the PianoStudio WSGI application."""
    r_root = (results_root or get_data_dir()).resolve()
    u_root = (uploads_root or (r_root / "ui-uploads")).resolve()
    g_root = (guide_root or get_guide_dir()).resolve()
    u_root.mkdir(parents=True, exist_ok=True)
    jobs = JobManager(
        results_root=r_root,
        runner=runner,
        uploads_root=u_root,
        youtube_downloader=youtube_downloader,
        stems_runner=stems_runner,
        lyrics_aligner=lyrics_aligner,
        lyrics_pdf_renderer=lyrics_pdf_renderer,
    )
    pack_jobs = PackExportManager(
        results_root=r_root,
        exporter=pack_exporter,
        shift_stems_fn=stems_shifter,
    )
    variant_lock = threading.Lock()
    v_runner = variant_runner

    def _run_variant(song_id: str, profile: str, key_mode: str, fingering: bool | None, force: bool) -> dict:
        if v_runner is not None:
            return v_runner(
                song_id=song_id,
                profile=profile,
                key_mode=key_mode,
                fingering=fingering,
                results_root=r_root,
                force=force,
            )
        from pianosheet.simplify import generate_variant

        return generate_variant(
            song_id=song_id,
            profile=profile,
            key_mode=key_mode,
            fingering=fingering,
            results_root=r_root,
            force=force,
        )

    def _render_lyrics_pdf_for_prewarm(
        song_id: str,
        target: str,
        variant_key: str | None,
        results_root: Path,
    ) -> Path:
        return render_cached_lyrics_pdf(
            song_id,
            target,
            variant_key,
            results_root,
            pdf_renderer=lyrics_pdf_renderer,
        )

    lan_manager = LanShareManager(
        r_root,
        run_variant_fn=_run_variant,
        render_lyrics_pdf_fn=_render_lyrics_pdf_for_prewarm,
        shift_stems_fn=stems_shifter,
        pack_exporter=pack_exporter,
        variant_lock=variant_lock,
    )

    @Request.application
    def app(req: Request) -> Response:
        path = req.path
        method = req.method

        if method == "GET" and path == "/":
            index_file = STATIC_DIR / "index.html"
            return Response(
                index_file.read_bytes(),
                mimetype="text/html; charset=utf-8",
                headers={"Cache-Control": "no-cache"},
            )

        if method == "GET" and path.startswith("/static/"):
            name = path[len("/static/") :]
            if name not in STATIC_ALLOWED_FILES:
                return Response("Not found", status=404)
            target = STATIC_DIR / name
            if not target.is_file():
                return Response("Not found", status=404)
            headers = {} if name in _STATIC_IMMUTABLE_FILES else {"Cache-Control": "no-cache"}
            return Response(target.read_bytes(), mimetype=_guess_mime(target), headers=headers)

        if method in {"GET", "HEAD"} and path == "/guide":
            return Response(b"", status=302, headers={"Location": "/guide/"})

        if (path.startswith("/api/") or path.startswith("/files/")) and not _is_trusted_api_client(req):
            return _json_response({"error": "Forbidden"}, status=403)
        if path.startswith("/api/") and method in {"POST", "PUT", "PATCH", "DELETE"} and not _is_trusted_origin(req):
            return _json_response({"error": "Forbidden cross-origin request"}, status=403)

        if method in {"GET", "HEAD"} and path == "/guide/":
            guide_index = g_root / "index.html"
            if guide_index.is_file():
                return _serve_file(req, guide_index, download=False)
            data = _GUIDE_PLACEHOLDER_HTML.encode("utf-8")
            headers = {"Cache-Control": "no-cache", "Content-Length": str(len(data))}
            if method == "HEAD":
                resp = Response(b"", status=200, mimetype="text/html; charset=utf-8", headers=headers, direct_passthrough=True)
                resp.headers["Content-Length"] = str(len(data))
                return resp
            return Response(data, status=200, mimetype="text/html; charset=utf-8", headers=headers)

        if method in {"GET", "HEAD"} and path.startswith("/guide/"):
            raw_sub = path[len("/guide/") :]
            if "%2e" in raw_sub.lower() or "%5c" in raw_sub.lower() or "%00" in raw_sub.lower():
                return Response("Bad path", status=400)
            decoded = urllib.parse.unquote(raw_sub)
            target = _safe_guide_path(decoded, g_root)
            if target is None:
                return Response("Not found", status=404)
            download = req.args.get("download") in {"1", "true"}
            return _serve_file(req, target, download=download)

        if method == "GET" and path == "/api/health":
            return _json_response(_nonblocking_health_payload())

        if method == "GET" and path == "/api/songs":
            return _json_response({"songs": scan_songs(r_root)})

        if method == "PATCH" and path.startswith("/api/songs/"):
            raw_sid = path[len("/api/songs/") :]
            if not raw_sid or "/" in raw_sid:
                return _json_response({"error": "Invalid song_id"}, status=400)
            song_id = urllib.parse.unquote(raw_sid).strip()
            if not _is_valid_segment(song_id):
                return _json_response({"error": "Invalid song_id"}, status=400)
            try:
                body = json.loads(req.get_data(as_text=True) or "{}")
            except json.JSONDecodeError:
                return _json_response({"error": "Invalid JSON body"}, status=400)
            if not isinstance(body, dict) or "title" not in body:
                return _json_response({"error": "Missing title"}, status=400)
            if jobs.is_song_active(song_id) or pack_jobs.is_song_active(song_id) or lan_manager.is_song_active(song_id):
                return _json_response(
                    {"error": "此曲目正在轉換或打包中，請等待完成後再改名"},
                    status=409,
                )
            op_lock = get_song_op_lock(song_id)
            if not op_lock.acquire(blocking=False):
                return _json_response(
                    {"error": "此曲目正在處理中，請稍後再試"},
                    status=409,
                )
            try:
                from pianosheet.simplify import PROFILE_LABELS

                clean_title = rename_song_metadata(
                    song_id,
                    body.get("title"),
                    r_root,
                    profile_labels=PROFILE_LABELS,
                )
            except ValueError as exc:
                return _json_response({"error": str(exc)}, status=400)
            except FileNotFoundError:
                return _json_response({"error": "找不到該曲目"}, status=404)
            finally:
                op_lock.release()
            return _json_response({"song_id": song_id, "title": clean_title})

        if method == "DELETE" and path.startswith("/api/songs/"):
            raw_sid = path[len("/api/songs/") :]
            if not raw_sid or "/" in raw_sid:
                return _json_response({"error": "Invalid song_id"}, status=400)
            song_id = urllib.parse.unquote(raw_sid).strip()
            if not _is_valid_segment(song_id):
                return _json_response({"error": "Invalid song_id"}, status=400)
            if jobs.is_song_active(song_id) or pack_jobs.is_song_active(song_id) or lan_manager.is_song_active(song_id):
                return _json_response(
                    {"error": "此曲目正在轉換或打包中，請等待完成後再刪除"},
                    status=409,
                )
            op_lock = get_song_op_lock(song_id)
            if not op_lock.acquire(blocking=False):
                return _json_response(
                    {"error": "此曲目正在處理中，請稍後再試"},
                    status=409,
                )
            try:
                removed = delete_song_results(song_id, r_root, u_root)
            except ValueError as exc:
                return _json_response({"error": str(exc)}, status=400)
            finally:
                op_lock.release()
            if not removed:
                return _json_response({"error": "找不到該曲目"}, status=404)
            return _json_response({"deleted": song_id, "removed": removed})

        if method == "GET" and path.startswith("/api/sync-map/variants/"):
            rest = path[len("/api/sync-map/variants/") :].split("/")
            if len(rest) != 2:
                return _json_response({"error": "Invalid variant sync-map path"}, status=400)
            song_id = urllib.parse.unquote(rest[0])
            variant_key = urllib.parse.unquote(rest[1])
            sm_path = _safe_variant_path(song_id, variant_key, "sync_map.json", r_root)
            if sm_path is None:
                return _json_response({"error": "Variant sync map not found"}, status=404)
            try:
                return _json_response(json.loads(sm_path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                return _json_response({"error": "Corrupt variant sync map"}, status=500)

        if method == "GET" and path.startswith("/api/sync-map/"):
            rest = path[len("/api/sync-map/") :].split("/")
            if len(rest) != 2:
                return _json_response({"error": "Invalid sync-map path"}, status=400)
            track_key = urllib.parse.unquote(rest[0])
            song_id = urllib.parse.unquote(rest[1])
            smap = load_or_synthesize_sync_map(track_key, song_id, r_root)
            if smap is None:
                return _json_response({"error": "Sync map not found"}, status=404)
            return _json_response(smap)

        if method == "POST" and path == "/api/variants/generate":
            from pianosheet.common import PianoSheetError
            from pianosheet.simplify import PROFILES, default_fingering_for_profile, make_variant_key

            try:
                payload = req.get_json(force=True, silent=False) or {}
            except Exception:
                return _json_response({"error": "Invalid JSON body"}, status=400)
            song_id = str(payload.get("song_id") or "").strip()
            profile = str(payload.get("profile") or "").strip()
            key_mode = str(payload.get("key_mode") or "original").strip()
            fing_raw = payload.get("fingering")
            force = bool(payload.get("force", False))
            if not song_id or "\x00" in song_id or "/" in song_id or "\\" in song_id or ".." in song_id:
                return _json_response({"error": f"Invalid song_id: {song_id!r}"}, status=400)
            if profile not in PROFILES:
                return _json_response({"error": f"Unsupported profile: {profile!r}"}, status=400)
            if key_mode not in {"original", "c_am"}:
                return _json_response({"error": f"Unsupported key_mode: {key_mode!r}"}, status=400)
            use_fing = default_fingering_for_profile(profile) if fing_raw is None else bool(fing_raw)
            vkey = make_variant_key(profile, key_mode, use_fing)
            try:
                with variant_lock:
                    rep = _run_variant(song_id, profile, key_mode, use_fing, force)
            except PianoSheetError as exc:
                return _json_response({"error": str(exc)}, status=400)
            except Exception as exc:
                return _json_response({"error": f"{type(exc).__name__}: {exc}"}, status=500)

            if rep.get("aliased_track_a") or vkey == "original__original__f0":
                ta_dir = r_root / "v2-track-a" / song_id
                urls = _existing_urls(
                    "track-a",
                    ta_dir,
                    {
                        "piano_pdf": f"{song_id}.piano.pdf",
                        "piano_wav": f"{song_id}.piano.wav",
                        "compare_wav": f"{song_id}.compare.wav",
                        "piano_musicxml": f"{song_id}.piano.musicxml",
                        "piano_mid": f"{song_id}.piano.mid",
                        "raw_mid": "raw_transkun.mid",
                        "proofread_md": "proofread.md",
                    },
                )
                entry = _build_variant_entry(song_id, vkey, rep, ta_dir)
                entry["urls"] = urls
                entry["aliased_track_a"] = True
                entry["sync_map_url"] = f"/api/sync-map/track-a/{urllib.parse.quote(song_id)}"
                return _json_response(entry)

            vdir = r_root / "v2-variants" / song_id / vkey
            entry = _build_variant_entry(song_id, vkey, rep, vdir)
            entry["sync_map_url"] = f"/api/sync-map/variants/{urllib.parse.quote(song_id)}/{urllib.parse.quote(vkey)}"
            return _json_response(entry)

        if method == "GET" and path == "/api/jobs":
            return _json_response(jobs.snapshot())

        if method == "POST" and path == "/api/convert-youtube":
            from pianosheet.common import PianoSheetError
            from pianosheet.youtube_dl import validate_youtube_url

            try:
                payload = req.get_json(force=True, silent=False) or {}
            except Exception:
                return _json_response({"error": "Invalid JSON body"}, status=400)
            raw_url = str(payload.get("url") or "").strip()
            try:
                valid_url = validate_youtube_url(raw_url)
            except PianoSheetError as exc:
                return _json_response({"error": str(exc)}, status=400)

            mode = str(payload.get("mode") or "both").strip()
            if mode not in {"both", "track_b", "track_a"}:
                return _json_response({"error": f"不支援的模式：{mode}"}, status=400)
            sep_mode = str(payload.get("sep_mode") or "piano").strip()
            if sep_mode not in {"piano", "instrumental", "none"}:
                return _json_response({"error": f"不支援的分離方式：{sep_mode}"}, status=400)
            vocal_octave = str(payload.get("vocal_octave") or "auto").strip()
            if vocal_octave not in {"auto", "0", "-12"}:
                return _json_response({"error": f"不支援的八度選項：{vocal_octave}"}, status=400)
            force = bool(payload.get("force", False))
            custom_title = str(payload.get("title") or "").strip()

            job = jobs.enqueue_youtube(
                url=valid_url,
                title=custom_title,
                mode=mode,
                sep_mode=sep_mode,
                vocal_octave=vocal_octave,
                force=force,
            )
            return _json_response({"jobs": [job]}, status=202)

        if method == "POST" and path == "/api/convert":
            uploaded = [f for f in req.files.getlist("files") if f and f.filename]
            if not uploaded:
                return _json_response({"error": "請至少選擇一個音檔"}, status=400)

            mode = (req.form.get("mode") or "both").strip()
            if mode not in {"both", "track_b", "track_a"}:
                return _json_response({"error": f"不支援的模式：{mode}"}, status=400)

            sep_mode = (req.form.get("sep_mode") or "piano").strip()
            if sep_mode not in {"piano", "instrumental", "none"}:
                return _json_response({"error": f"不支援的分離方式：{sep_mode}"}, status=400)

            vocal_octave = (req.form.get("vocal_octave") or "auto").strip()
            if vocal_octave not in {"auto", "0", "-12"}:
                return _json_response({"error": f"不支援的八度選項：{vocal_octave}"}, status=400)

            force = (req.form.get("force") or "").lower() in {"1", "true", "yes", "on"}
            custom_title = (req.form.get("title") or "").strip()

            # Two-phase validation: validate ALL files & check active jobs before saving/enqueueing any
            validated_uploads: list[tuple[object, str, str]] = []
            seen_ids: set[str] = set()
            for f in uploaded:
                ext = Path(f.filename).suffix.lower()
                if ext not in ALLOWED_AUDIO_EXTS:
                    return _json_response(
                        {
                            "error": f"不支援的檔案格式：{f.filename}（支援：{', '.join(sorted(ALLOWED_AUDIO_EXTS))}）"
                        },
                        status=400,
                    )
                song_id = sanitize_song_id(f.filename)
                if song_id in seen_ids or jobs.has_active_job_for_song(song_id):
                    return _json_response(
                        {"error": f"歌曲 {song_id} 正在轉換中或批次內重複，請稍後再試"},
                        status=409,
                    )
                seen_ids.add(song_id)
                validated_uploads.append((f, ext, song_id))

            saved_jobs: list[dict] = []
            for f, ext, song_id in validated_uploads:
                dest_path = u_root / f"{song_id}{ext}"
                f.save(str(dest_path))
                # Pass None when no explicit title was entered so _default_runner can preserve custom_title
                title = custom_title if (len(validated_uploads) == 1 and custom_title) else None
                saved_jobs.append(
                    jobs.enqueue(
                        song_id=song_id,
                        title=title,
                        audio_path=dest_path,
                        mode=mode,
                        sep_mode=sep_mode,
                        vocal_octave=vocal_octave,
                        force=force,
                    )
                )
            return _json_response({"jobs": saved_jobs}, status=202)

        if method == "POST" and path == "/api/stems/shift":
            from pianosheet.common import PianoSheetError
            from pianosheet.piano_sep import build_shifted_stems, shift_tag

            try:
                payload = req.get_json(force=True, silent=False) or {}
            except Exception:
                return _json_response({"error": "Invalid JSON body"}, status=400)
            song_id = str(payload.get("song_id") or "").strip()
            if not _is_valid_segment(song_id):
                return _json_response({"error": f"Invalid song_id: {song_id!r}"}, status=400)
            raw_semi = payload.get("semitones")
            if isinstance(raw_semi, bool) or not isinstance(raw_semi, int):
                return _json_response({"error": f"Invalid semitones: {raw_semi!r}"}, status=400)
            try:
                tag = shift_tag(raw_semi)
            except PianoSheetError as exc:
                return _json_response({"error": str(exc)}, status=400)
            force = bool(payload.get("force", False))

            stems_meta_p = r_root / "v2-track-a" / song_id / "stems" / "stems.json"
            if not stems_meta_p.is_file():
                return _json_response({"error": f"找不到 {song_id} 的原調分軌，請先抽取練習分軌"}, status=400)

            shifter = stems_shifter or build_shifted_stems
            try:
                with get_song_op_lock(song_id):
                    res = shifter(song_id, raw_semi, r_root, force=force)
            except PianoSheetError as exc:
                return _json_response({"error": str(exc)}, status=400)
            except Exception as exc:
                return _json_response({"error": f"{type(exc).__name__}: {exc}"}, status=500)

            sdir = r_root / "v2-track-a" / song_id / "stems" / tag
            urls: dict[str, str] = {}
            for key, fn in (("vocals", "vocals.mp3"), ("piano", "piano.mp3"), ("band", "band.mp3")):
                if (sdir / fn).is_file():
                    urls[key] = _stem_file_url(song_id, fn, shift_tag=tag)
            return _json_response({
                "song_id": song_id,
                "semitones": raw_semi,
                "duration_s": float(res.get("duration_s") or 0.0),
                "has_band": bool(res.get("has_band", "band" in urls)),
                "cached": bool(res.get("cached", False)),
                "urls": urls,
            })

        if method == "POST" and path == "/api/stems/extract":
            from pianosheet.simplify import resolve_song_sources

            try:
                payload = req.get_json(force=True, silent=False) or {}
            except Exception:
                return _json_response({"error": "Invalid JSON body"}, status=400)
            song_id = str(payload.get("song_id") or "").strip()
            if not song_id or "\x00" in song_id or "/" in song_id or "\\" in song_id or ".." in song_id:
                return _json_response({"error": f"Invalid song_id: {song_id!r}"}, status=400)
            sep_mode = str(payload.get("sep_mode") or "piano").strip()
            if sep_mode not in {"piano", "instrumental"}:
                return _json_response({"error": f"不支援的分離方式：{sep_mode}"}, status=400)
            force = bool(payload.get("force", False))

            srcs = resolve_song_sources(song_id, r_root)
            if srcs["audio_path"] is None:
                return _json_response(
                    {"error": f"找不到 {song_id} 的原始音檔，無法補抽練習分軌"},
                    status=400,
                )
            job = jobs.enqueue_stems(
                song_id=song_id,
                title=srcs["title"] or song_id,
                audio_path=srcs["audio_path"],
                sep_mode=sep_mode,
                force=force,
            )
            return _json_response({"jobs": [job]}, status=202)

        if method == "POST" and path == "/api/lyrics/align":
            from pianosheet.lyrics_align import _get_song_lock

            try:
                payload = req.get_json(force=True, silent=False) or {}
            except Exception:
                return _json_response({"error": "Invalid JSON body"}, status=400)
            song_id = str(payload.get("song_id") or "").strip()
            raw_text = str(payload.get("raw_text") or "")
            source_format = str(payload.get("source_format") or "paste").strip() or "paste"
            language_hint = str(payload.get("language_hint") or "auto").strip() or "auto"
            bilingual_mode = str(payload.get("bilingual_mode") or "auto").strip().lower() or "auto"
            if bilingual_mode not in {"auto", "none", "orig_first", "trans_first"}:
                return _json_response({"error": f"不支援的雙語模式：{bilingual_mode}"}, status=400)
            device = str(payload.get("device") or "auto").strip() or "auto"
            preserve_locked = bool(payload.get("preserve_locked", True))
            if not _is_valid_segment(song_id):
                return _json_response({"error": f"Invalid song_id: {song_id!r}"}, status=400)
            if not raw_text.strip():
                return _json_response({"error": "請輸入歌詞內容"}, status=400)
            with _get_song_lock(song_id):
                if jobs.is_lyrics_align_active(song_id):
                    return _json_response(
                        {"error": "此曲目已有歌詞對齊工作進行中，請等待完成後再提交"},
                        status=409,
                    )
                job = jobs.enqueue_lyrics_align(
                    song_id=song_id,
                    raw_text=raw_text,
                    source_format=source_format,
                    language_hint=language_hint,
                    bilingual_mode=bilingual_mode,
                    device=device,
                    preserve_locked=preserve_locked,
                )
            return _json_response({"job": job, "jobs": [job]}, status=202)

        if method == "POST" and path == "/api/lyrics/render-pdf":
            from pianosheet.lyrics_align import load_lyrics

            try:
                payload = req.get_json(force=True, silent=False) or {}
            except Exception:
                return _json_response({"error": "Invalid JSON body"}, status=400)
            song_id = str(payload.get("song_id") or "").strip()
            target = str(payload.get("target") or "").strip()
            variant_key_raw = payload.get("variant_key")
            variant_key = str(variant_key_raw).strip() if variant_key_raw is not None else None
            if variant_key == "":
                variant_key = None
            if not _is_valid_segment(song_id):
                return _json_response({"error": f"Invalid song_id: {song_id!r}"}, status=400)
            if not target:
                return _json_response({"error": "Missing target"}, status=400)

            try:
                lyrics_data = load_lyrics(song_id, r_root)
            except Exception as exc:
                return _json_response({"error": str(exc)}, status=500)
            if not lyrics_data:
                return _json_response({"error": "找不到該曲目的歌詞資料"}, status=404)

            resolved = _resolve_lyrics_pdf_target(song_id, target, variant_key, r_root)
            if resolved is None:
                return _json_response({"error": "找不到對應的 MusicXML 樂譜檔案"}, status=404)
            xml_path, view_kind, smap, solo_source, cache_prefix = resolved
            rev = int(lyrics_data.get("revision") or 1)
            from pianosheet.score_assets import _read_variant_lyrics_meta

            solo_meta_req: dict | None = None
            if view_kind == "variant_solo" and variant_key:
                solo_meta_req = _read_variant_lyrics_meta(song_id, variant_key, r_root)
                if solo_source and "solo_source" not in solo_meta_req:
                    solo_meta_req["solo_source"] = solo_source
            elif solo_source:
                solo_meta_req = {"solo_source": solo_source}
            cache_filename = _lyrics_pdf_cache_filename(cache_prefix, rev, Path(xml_path), smap, solo_meta=solo_meta_req or None)
            cached_path = _safe_lyrics_pdf_path(song_id, cache_filename, r_root)
            if cached_path is not None and cached_path.stat().st_size > 0:
                return _json_response(
                    {
                        "ready": True,
                        "url": _lyrics_pdf_url(song_id, cache_filename),
                        "filename": cache_filename,
                        "revision": rev,
                    },
                    status=200,
                )

            job = jobs.enqueue_lyrics_pdf(
                song_id=song_id,
                target=target,
                variant_key=variant_key,
                xml_path=xml_path,
                view_kind=view_kind,
                sync_map=smap,
                solo_source=solo_source,
                cache_prefix=cache_prefix,
                cache_filename=cache_filename,
                revision=rev,
                lyrics_data=lyrics_data,
            )
            return _json_response(
                {
                    "ready": False,
                    "job_id": job["id"],
                    "url": _lyrics_pdf_url(song_id, cache_filename),
                    "filename": cache_filename,
                    "revision": rev,
                },
                status=202,
            )

        if path.startswith("/api/lyrics/"):
            raw_sid = path[len("/api/lyrics/") :]
            if not raw_sid or "/" in raw_sid:
                return _json_response({"error": "Invalid song_id"}, status=400)
            song_id = urllib.parse.unquote(raw_sid).strip()
            if not _is_valid_segment(song_id):
                return _json_response({"error": "Invalid song_id"}, status=400)

            from pianosheet.lyrics_align import _get_song_lock, load_lyrics, recompute_cue_phrases, save_lyrics_atomic

            if method == "GET":
                try:
                    data = load_lyrics(song_id, r_root)
                except Exception as exc:
                    return _json_response({"error": str(exc)}, status=500)
                if data is None:
                    return _json_response({"exists": False})
                return _json_response(data)

            if method == "PUT":
                try:
                    payload = req.get_json(force=True, silent=False) or {}
                except Exception:
                    return _json_response({"error": "Invalid JSON body"}, status=400)
                if "base_revision" not in payload or payload["base_revision"] is None:
                    return _json_response({"error": "Missing base_revision"}, status=400)
                try:
                    base_rev = int(payload["base_revision"])
                except (TypeError, ValueError):
                    return _json_response({"error": "Invalid base_revision"}, status=400)

                with _get_song_lock(song_id):
                    if jobs.is_lyrics_align_active(song_id):
                        return _json_response(
                            {"error": "歌詞對齊工作進行中，請等待完成後再儲存"},
                            status=409,
                        )
                    try:
                        current = load_lyrics(song_id, r_root)
                    except Exception as exc:
                        return _json_response({"error": str(exc)}, status=500)
                    if current is None:
                        return _json_response({"error": "找不到該曲目的歌詞資料"}, status=404)
                    cur_rev = int(current.get("revision") or 0)
                    if cur_rev != base_rev:
                        return _json_response(
                            {
                                "error": "歌詞版本已更新，請重新載入後再儲存",
                                "current_revision": cur_rev,
                            },
                            status=409,
                        )
                    updated = dict(current)
                    for k, v in payload.items():
                        if k in {"base_revision", "revision", "song_id", "version", "cue_phrases", "exists"}:
                            continue
                        updated[k] = v
                    updated["song_id"] = song_id
                    updated["version"] = int(current.get("version") or 1)
                    updated["revision"] = cur_rev + 1
                    updated["updated_at"] = datetime.now(timezone.utc).isoformat()
                    updated["cue_phrases"] = recompute_cue_phrases(updated)
                    save_lyrics_atomic(song_id, updated, r_root)
                return _json_response(updated, status=200)

            if method == "DELETE":
                with _get_song_lock(song_id):
                    if jobs.is_lyrics_align_active(song_id):
                        return _json_response(
                            {"error": "歌詞對齊工作進行中，請等待完成後再刪除"},
                            status=409,
                        )
                    base = (r_root / "v2-lyrics").resolve()
                    target_dir = (base / song_id).resolve()
                    try:
                        if not target_dir.is_relative_to(base):
                            return _json_response({"error": "Invalid song_id"}, status=400)
                    except AttributeError:
                        if str(base) not in str(target_dir):
                            return _json_response({"error": "Invalid song_id"}, status=400)
                    if not target_dir.is_dir():
                        return _json_response({"error": "找不到該曲目的歌詞資料"}, status=404)
                    shutil.rmtree(target_dir)
                return _json_response({"deleted": song_id}, status=200)

            return _json_response({"error": "Method not allowed"}, status=405)

        if path.startswith("/api/export-pack/"):
            raw_rest = path[len("/api/export-pack/") :]
            parts = raw_rest.split("/")
            if len(parts) == 2 and parts[1] == "status" and method == "GET":
                song_id = urllib.parse.unquote(parts[0]).strip()
                if not _is_valid_segment(song_id):
                    return _json_response({"error": "Invalid song_id"}, status=400)
                audio_bitrate = str(req.args.get("audio_bitrate") or "160k").strip() or "160k"
                return _json_response(pack_jobs.get_status(song_id, audio_bitrate=audio_bitrate), status=200)
            if len(parts) == 1 and parts[0] and method == "POST":
                song_id = urllib.parse.unquote(parts[0]).strip()
                if not _is_valid_segment(song_id):
                    return _json_response({"error": "Invalid song_id"}, status=400)
                if not _song_has_any_track(song_id, r_root):
                    return _json_response({"error": "找不到該曲目"}, status=404)
                payload = req.get_json(force=False, silent=True) or {}
                if not isinstance(payload, dict):
                    payload = {}
                force = bool(payload.get("force", False))
                audio_bitrate = str(payload.get("audio_bitrate") or "160k").strip() or "160k"
                body, status = pack_jobs.enqueue_or_get(song_id, audio_bitrate=audio_bitrate, force=force)
                return _json_response(body, status=status)
            return _json_response({"error": "Not found"}, status=404)

        if path.startswith("/api/lan-share/"):
            if not _is_trusted_local_control(req):
                return _json_response({"error": "僅限本機控制介面存取"}, status=403)
            if method == "GET" and path == "/api/lan-share/status":
                return _json_response(lan_manager.get_status())
            if method == "POST" and path == "/api/lan-share/start":
                payload = req.get_json(force=False, silent=True) or {}
                if not isinstance(payload, dict):
                    return _json_response({"error": "Invalid JSON body"}, status=400)
                song_ids = payload.get("song_ids")
                options = payload.get("options")
                selected_ip = payload.get("ip")
                try:
                    st = lan_manager.start(song_ids, options=options, selected_ip=selected_ip)
                except ValueError as exc:
                    return _json_response({"error": str(exc)}, status=400)
                return _json_response(st)
            if method == "POST" and path == "/api/lan-share/switch-ip":
                payload = req.get_json(force=False, silent=True) or {}
                if not isinstance(payload, dict):
                    return _json_response({"error": "Invalid JSON body"}, status=400)
                try:
                    st = lan_manager.switch_ip(str(payload.get("ip") or ""))
                except ValueError as exc:
                    return _json_response({"error": str(exc)}, status=400)
                return _json_response(st)
            if method == "GET" and path == "/api/lan-share/download":
                info = lan_manager.get_download_info()
                if info is None:
                    return _json_response({"error": "目前沒有可下載的曲包"}, status=404)
                dl_path, dl_name = info
                return send_file(
                    dl_path,
                    req.environ,
                    mimetype="application/zip",
                    as_attachment=True,
                    download_name=dl_name,
                    conditional=True,
                )
            if method == "POST" and path == "/api/lan-share/stop":
                raw_body = req.get_data(as_text=True).strip()
                if raw_body:
                    try:
                        payload = json.loads(raw_body)
                    except json.JSONDecodeError:
                        return _json_response({"error": "Invalid JSON body"}, status=400)
                    if not isinstance(payload, dict):
                        return _json_response({"error": "Invalid JSON body"}, status=400)
                else:
                    payload = {}
                force = bool(payload.get("force", False))
                return _json_response(lan_manager.stop(force=force))
            return _json_response({"error": "Not found"}, status=404)

        if method == "GET" and path.startswith("/files/packs/"):
            rest = path[len("/files/packs/") :].split("/")
            if len(rest) != 1:
                return Response("Bad file path", status=400)
            filename = urllib.parse.unquote(rest[0])
            target = _safe_pack_path(filename, r_root)
            if target is None:
                return Response("Not found", status=404)
            return send_file(
                target,
                req.environ,
                mimetype="application/zip",
                as_attachment=True,
                download_name=target.name,
                conditional=True,
            )

        if method == "GET" and path.startswith("/files/lyrics-pdf/"):
            rest = path[len("/files/lyrics-pdf/") :].split("/")
            if len(rest) != 2:
                return Response("Bad file path", status=400)
            song_id = urllib.parse.unquote(rest[0])
            filename = urllib.parse.unquote(rest[1])
            target = _safe_lyrics_pdf_path(song_id, filename, r_root)
            if target is None:
                return Response("Not found", status=404)
            download = req.args.get("download") in {"1", "true"}
            return _serve_file(req, target, download=download)

        if method == "GET" and path.startswith("/files/stems/"):
            raw_rest = path[len("/files/stems/") :]
            if "%2e" in raw_rest.lower() or "%5c" in raw_rest.lower() or "%00" in raw_rest.lower():
                return Response("Bad file path", status=400)
            rest = raw_rest.split("/")
            if len(rest) == 2:
                song_id = urllib.parse.unquote(rest[0])
                filename = urllib.parse.unquote(rest[1])
                target = _safe_stem_path(song_id, filename, r_root)
            elif len(rest) == 3:
                song_id = urllib.parse.unquote(rest[0])
                s_tag = urllib.parse.unquote(rest[1])
                filename = urllib.parse.unquote(rest[2])
                target = _safe_stem_path(song_id, filename, r_root, shift_tag=s_tag)
            else:
                return Response("Bad file path", status=400)
            if target is None:
                return Response("Not found", status=404)
            download = req.args.get("download") in {"1", "true"}
            return _serve_file(req, target, download=download)

        if method == "GET" and path.startswith("/files/variants/"):
            rest = path[len("/files/variants/") :].split("/")
            if len(rest) != 3:
                return Response("Bad file path", status=400)
            song_id = urllib.parse.unquote(rest[0])
            variant_key = urllib.parse.unquote(rest[1])
            filename = urllib.parse.unquote(rest[2])
            target = _safe_variant_path(song_id, variant_key, filename, r_root)
            if target is None:
                return Response("Not found", status=404)
            download = req.args.get("download") in {"1", "true"}
            return _serve_musicxml_with_optional_lyrics(
                req,
                target,
                track_key="variants",
                song_id=song_id,
                filename=filename,
                results_root=r_root,
                download=download,
                variant_key=variant_key,
            )

        if method == "GET" and path.startswith("/files/"):
            rest = path[len("/files/") :].split("/")
            if len(rest) != 3:
                return Response("Bad file path", status=400)
            track_key = urllib.parse.unquote(rest[0])
            song_id = urllib.parse.unquote(rest[1])
            filename = urllib.parse.unquote(rest[2])
            target = _safe_result_path(track_key, song_id, filename, r_root)
            if target is None:
                return Response("Not found", status=404)
            download = req.args.get("download") in {"1", "true"}
            return _serve_musicxml_with_optional_lyrics(
                req,
                target,
                track_key=track_key,
                song_id=song_id,
                filename=filename,
                results_root=r_root,
                download=download,
            )

        return Response("Not found", status=404)

    app.close_lan_share = lan_manager.close
    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PianoStudio Local Web UI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7860)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)

    if args.self_test:
        from pianosheet.selftest_ui import run_self_test

        return run_self_test()

    app = create_app()
    url = f"http://{args.host}:{args.port}"
    print(f"🎹 PianoStudio running at {url}")
    print("   Press Ctrl+C to stop.")
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    server = make_server(args.host, args.port, app, threaded=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down PianoStudio.")
    finally:
        if hasattr(app, "close_lan_share"):
            try:
                app.close_lan_share()
            except Exception:
                pass
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
