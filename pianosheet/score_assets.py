"""Shared zero-werkzeug score asset path resolution, sync-map synthesis, and lyrics injection."""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import xml.sax.saxutils
from datetime import datetime, timezone
from pathlib import Path

LYRICS_INJECT_VERSION: int = 2
TRACK_DIR_MAP = {"track-a": "v2-track-a", "track-b": "v2-track-b"}


def _is_valid_segment(seg: str) -> bool:
    if not isinstance(seg, str):
        return False
    from pianosheet.common import PianoSheetError, validate_song_id

    try:
        validate_song_id(seg)
    except PianoSheetError:
        return False
    return True


def _safe_result_path(track_key: str, song_id: str, filename: str, results_root: Path) -> Path | None:
    sub = TRACK_DIR_MAP.get(track_key)
    if not sub:
        return None
    if not song_id or not filename or "\x00" in song_id or "\x00" in filename:
        return None
    if "/" in song_id or "\\" in song_id or ".." in song_id:
        return None
    if "/" in filename or "\\" in filename or ".." in filename:
        return None
    base = (results_root / sub).resolve()
    target = (base / song_id / filename).resolve()
    try:
        if not target.is_relative_to(base):
            return None
    except AttributeError:
        if str(base) not in str(target):
            return None
    return target if target.is_file() else None


def _safe_variant_path(
    song_id: str,
    variant_key: str,
    filename: str,
    results_root: Path,
) -> Path | None:
    for seg in (song_id, variant_key, filename):
        if not seg or "\x00" in seg or "/" in seg or "\\" in seg or ".." in seg:
            return None
    base = (results_root / "v2-variants").resolve()
    target = (base / song_id / variant_key / filename).resolve()
    try:
        if not target.is_relative_to(base):
            return None
    except AttributeError:
        if str(base) not in str(target):
            return None
    return target if target.is_file() else None


def _read_variant_lyrics_meta(song_id: str, variant_key: str, results_root: Path) -> dict:
    rep_path = _safe_variant_path(song_id, variant_key, "report.json", results_root)
    if rep_path is None:
        return {}
    try:
        rep = json.loads(rep_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    out: dict = {}
    if rep.get("solo_source"):
        out["solo_source"] = str(rep["solo_source"])
    if isinstance(rep.get("vocal_bars"), list):
        out["vocal_bars"] = sorted(int(x) for x in rep["vocal_bars"])
    if isinstance(rep.get("lyric_anchor_slots"), list):
        out["lyric_anchor_slots"] = sorted(int(x) for x in rep["lyric_anchor_slots"])
    if isinstance(rep.get("lyric_coalesce_map"), dict):
        out["lyric_coalesce_map"] = {int(k): int(v) for k, v in rep["lyric_coalesce_map"].items()}
    return out


def lyrics_pdf_cache_filename(
    cache_prefix: str,
    revision: int,
    xml_path: Path,
    sync_map: dict | None = None,
    solo_meta: dict | None = None,
) -> str:
    """Shared fingerprinted cache filename incorporating injection version, XML, sync_map & solo meta."""
    h = hashlib.sha256()
    h.update(f"v{LYRICS_INJECT_VERSION}".encode("ascii"))
    h.update(b"\0")
    try:
        h.update(Path(xml_path).read_bytes())
    except OSError:
        h.update(str(xml_path).encode("utf-8"))
    h.update(b"\0")
    if sync_map is not None:
        h.update(json.dumps(sync_map, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    h.update(b"\0")
    if solo_meta:
        h.update(json.dumps(solo_meta, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    score_fp = h.hexdigest()[:8]
    return f"{cache_prefix}_r{int(revision)}_s{score_fp}_l1.pdf"


def resolve_lyrics_pdf_cache_filename(
    song_id: str,
    target: str,
    variant_key: str | None,
    revision: int,
    results_root: Path,
    *,
    xml_path: Path | None = None,
    sync_map: dict | None = None,
    solo_meta: dict | None = None,
) -> str | None:
    """Single canonical fingerprinted PDF cache filename resolver shared by ui.py & song_pack.py."""
    if target == "a_piano":
        xp = xml_path or _safe_result_path("track-a", song_id, f"{song_id}.piano.musicxml", results_root)
        smap = sync_map if sync_map is not None else load_or_synthesize_sync_map("track-a", song_id, results_root)
        prefix = "a_piano"
        smeta = solo_meta
    elif target == "b_piano":
        xp = xml_path or _safe_result_path("track-b", song_id, f"{song_id}.piano.musicxml", results_root)
        smap = sync_map if sync_map is not None else load_or_synthesize_sync_map("track-b", song_id, results_root)
        prefix = "b_piano"
        smeta = solo_meta
    elif target == "b_leadsheet":
        xp = xml_path or _safe_result_path("track-b", song_id, f"{song_id}.leadsheet.musicxml", results_root)
        smap = sync_map if sync_map is not None else load_or_synthesize_sync_map("track-b", song_id, results_root)
        prefix = "b_leadsheet"
        smeta = solo_meta
    elif target in {"variant", "variant_piano", "variant_solo", "accomp"} and variant_key:
        xp = xml_path or _safe_variant_path(song_id, variant_key, f"{song_id}.piano.musicxml", results_root)
        smap = sync_map if sync_map is not None else _read_variant_sync_map(song_id, variant_key, results_root)
        smeta = solo_meta if solo_meta is not None else _read_variant_lyrics_meta(song_id, variant_key, results_root)
        safe_vkey = re.sub(r"[^A-Za-z0-9_-]+", "_", variant_key)
        prefix = f"variant_{safe_vkey}"
    else:
        return None
    if xp is None:
        return None
    return lyrics_pdf_cache_filename(prefix, revision, Path(xp), sync_map=smap, solo_meta=smeta or None)


def _read_variant_solo_source(song_id: str, variant_key: str, results_root: Path) -> str | None:
    return _read_variant_lyrics_meta(song_id, variant_key, results_root).get("solo_source")


def _read_variant_sync_map(song_id: str, variant_key: str, results_root: Path) -> dict | None:
    sm_path = _safe_variant_path(song_id, variant_key, "sync_map.json", results_root)
    if sm_path is None:
        return None
    try:
        return json.loads(sm_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _resolve_xml_view_kind(
    track_key: str,
    filename: str,
    variant_key: str | None = None,
    solo_source: str | None = None,
) -> tuple[str | None, str | None]:
    low = filename.lower()
    if track_key == "track-b":
        if low.endswith(".leadsheet.musicxml"):
            return "b_leadsheet", None
        if low.endswith(".piano.musicxml"):
            return "b_piano", None
    elif track_key == "track-a":
        if low.endswith(".piano.musicxml"):
            return "a_piano", None
    elif track_key == "variants" and variant_key:
        if variant_key.startswith(("solo_novice__", "solo_beginner__", "solo_standard__", "solo_concert__")):
            return "variant_solo", solo_source
        if variant_key.startswith(("accomp_", "original__")):
            return "accomp", None
    return None, None


def load_or_synthesize_sync_map(track_key: str, song_id: str, results_root: Path) -> dict | None:
    """Return sync_map.json if present, or synthesize one from playback.json / report.json."""
    sub = TRACK_DIR_MAP.get(track_key)
    if not sub or not song_id or "/" in song_id or "\\" in song_id or ".." in song_id:
        return None
    song_dir = (results_root / sub / song_id).resolve()
    base = (results_root / sub).resolve()
    try:
        if not song_dir.is_relative_to(base) or not song_dir.is_dir():
            return None
    except AttributeError:
        if str(base) not in str(song_dir) or not song_dir.is_dir():
            return None

    sm_path = song_dir / "sync_map.json"
    if sm_path.is_file():
        try:
            return json.loads(sm_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass

    rep_path = song_dir / "report.json"
    if not rep_path.is_file():
        return None
    try:
        rep = json.loads(rep_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    bpm = float(rep.get("bpm_raw") or rep.get("bpm") or 120.0)
    shift_s = float(rep.get("outputs", {}).get("compare_wav", {}).get("shift_s") or 0.0)

    # Check cached SheetSage2 playback.json for exact per-measure real-audio mapping
    pb_candidates = [
        results_root / "v2-track-b" / song_id / "ss2" / "playback.json",
        results_root / "stage3-v1-ab" / song_id / "ss2" / "playback.json",
    ]
    for pb_path in pb_candidates:
        if pb_path.is_file():
            try:
                pb = json.loads(pb_path.read_text(encoding="utf-8"))
                raw_ms = pb.get("measures") or []
                if raw_ms:
                    measures = []
                    for rm in raw_ms:
                        ss = float(rm["score_start"])
                        se = float(rm["score_end"])
                        lr = float(rm.get("leading_rest", 0.0))
                        tr = float(rm.get("trailing_rest", 0.0))
                        measures.append(
                            {
                                "index": int(rm["index"]),
                                "score_start_wn": round(ss, 6),
                                "score_end_wn": round(se, 6),
                                "active_start_wn": round(ss + lr, 6),
                                "active_end_wn": round(max(ss + lr + 0.0625, se - tr), 6),
                                "audio_start_s": round(float(rm["start"]), 4),
                                "audio_end_s": round(float(rm["end"]), 4),
                            }
                        )
                    return {
                        "bpm": round(bpm),
                        "bpm_raw": bpm,
                        "compare_shift_s": round(shift_s, 4),
                        "measures": measures,
                    }
            except (OSError, json.JSONDecodeError, KeyError, ValueError):
                continue

    # Uniform measure fallback from report.json
    n_meas = max(1, int(rep.get("n_measures") or 1))
    meter_txt = str(rep.get("meter") or "4/4")
    try:
        m_num, m_den = (int(x) for x in meter_txt.split("/", 1))
        bar_wn = m_num / max(1, m_den)
    except (ValueError, ZeroDivisionError):
        bar_wn = 1.0
    if bar_wn < 0.25:
        bar_wn = 1.0
    bar_s = bar_wn * 4.0 * (60.0 / max(30.0, bpm))
    t0 = max(0.0, shift_s)
    return {
        "bpm": round(bpm),
        "bpm_raw": bpm,
        "compare_shift_s": round(shift_s, 4),
        "measures": [
            {
                "index": i,
                "score_start_wn": round(i * bar_wn, 6),
                "score_end_wn": round((i + 1) * bar_wn, 6),
                "active_start_wn": round(i * bar_wn, 6),
                "active_end_wn": round((i + 1) * bar_wn, 6),
                "audio_start_s": round(t0 + i * bar_s, 4),
                "audio_end_s": round(t0 + (i + 1) * bar_s, 4),
            }
            for i in range(n_meas)
        ],
    }


def inject_lyrics_for_score(
    xml_bytes: bytes,
    track_key: str,
    filename: str,
    song_id: str,
    results_root: Path,
    variant_key: str | None = None,
) -> bytes | None:
    """Inject aligned lyrics or cues into MusicXML bytes; return None if no lyrics or unsupported view."""
    from pianosheet.lyrics_align import load_lyrics
    from pianosheet.lyrics_xml import inject_lyrics_into_musicxml

    try:
        lyrics_data = load_lyrics(song_id, results_root)
    except Exception:
        lyrics_data = None
    if not lyrics_data:
        return None

    solo_meta = (
        _read_variant_lyrics_meta(song_id, variant_key, results_root)
        if (track_key == "variants" and variant_key)
        else {}
    )
    solo_source = solo_meta.get("solo_source")
    view_kind, eff_solo = _resolve_xml_view_kind(
        track_key,
        filename,
        variant_key=variant_key,
        solo_source=solo_source,
    )
    if view_kind is None:
        return None

    smap = (
        _read_variant_sync_map(song_id, variant_key, results_root)
        if (track_key == "variants" and variant_key)
        else load_or_synthesize_sync_map(track_key, song_id, results_root)
    )
    v_bars = set(solo_meta["vocal_bars"]) if "vocal_bars" in solo_meta else None
    a_slots = set(solo_meta["lyric_anchor_slots"]) if "lyric_anchor_slots" in solo_meta else None
    c_map = solo_meta.get("lyric_coalesce_map") if "lyric_coalesce_map" in solo_meta else None
    return inject_lyrics_into_musicxml(
        xml_bytes,
        lyrics_data,
        view_kind,
        sync_map=smap,
        solo_source=eff_solo,
        vocal_bars=v_bars,
        lyric_anchor_slots=a_slots,
        lyric_coalesce_map=c_map,
    )


_song_locks_guard = threading.Lock()
_song_locks: dict[str, threading.RLock] = {}


def get_song_op_lock(song_id: str) -> threading.RLock:
    """Return a per-song re-entrant lock shared across rename, delete, and pack export."""
    with _song_locks_guard:
        lock = _song_locks.get(song_id)
        if lock is None:
            lock = threading.RLock()
            _song_locks[song_id] = lock
        return lock


def resolve_song_display_title(
    song_id: str, ta_rep: dict | None, tb_rep: dict | None
) -> str:
    """Resolve canonical display title with custom_title priority and ' — Piano' stripping."""
    def has_custom_title(rep: dict | None) -> bool:
        return bool(
            rep
            and rep.get("custom_title") is True
            and isinstance(rep.get("title"), str)
            and rep["title"].strip()
        )

    ta_custom = has_custom_title(ta_rep)
    tb_custom = has_custom_title(tb_rep)

    if ta_custom and tb_custom:
        ta_updated = str(ta_rep.get("title_updated_at") or "")
        tb_updated = str(tb_rep.get("title_updated_at") or "")
        selected = tb_rep if tb_updated >= ta_updated else ta_rep
        return str(selected["title"]).strip()
    if tb_custom:
        return str(tb_rep["title"]).strip()
    if ta_custom:
        return str(ta_rep["title"]).strip()

    if tb_rep and isinstance(tb_rep.get("title"), str) and tb_rep["title"].strip():
        return str(tb_rep["title"]).strip()

    if ta_rep and isinstance(ta_rep.get("title"), str) and ta_rep["title"].strip():
        title = str(ta_rep["title"]).strip()
        suffix = " — Piano"
        if title.endswith(suffix):
            title = title[:-len(suffix)].strip()
        if title:
            return title

    return song_id


def _atomic_write_text(path: Path, text: str) -> None:
    tmp_path = path.with_name(f".{path.name}.tmp")
    tmp_path.write_text(text, encoding="utf-8")
    os.replace(tmp_path, path)


def _atomic_write_json(path: Path, data: dict) -> None:
    tmp_path = path.with_name(f".{path.name}.tmp")
    tmp_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_path, path)


def update_musicxml_titles(xml_path: Path, new_title: str) -> bool:
    """Safely update <work-title> and <movement-title> while preserving XML declaration and DOCTYPE."""
    if not xml_path.is_file():
        return False

    text = xml_path.read_text(encoding="utf-8", errors="replace")
    escaped = xml.sax.saxutils.escape(new_title)
    updated = text

    for tag in ("work-title", "movement-title"):
        pattern = re.compile(rf"(<{tag}>)(.*?)(</{tag}>)", re.DOTALL)
        updated = pattern.sub(lambda m: f"{m.group(1)}{escaped}{m.group(3)}", updated)

    if updated == text:
        return False

    _atomic_write_text(xml_path, updated)
    return True


def rename_song_metadata(
    song_id: str,
    new_title: str,
    results_root: Path,
    *,
    profile_labels: dict[str, str] | None = None,
) -> str:
    """Atomically rename song in Track A/B reports, variants, MusicXML titles, and clear lyrics pdf_cache."""
    if not _is_valid_segment(song_id):
        raise ValueError("Invalid song_id")

    clean = re.sub(r"[\x00-\x1f\x7f]", "", str(new_title or "")).strip()
    if not 1 <= len(clean) <= 120:
        raise ValueError("歌名長度須為 1 到 120 字元")

    track_dirs = {
        "a": results_root / TRACK_DIR_MAP["track-a"] / song_id,
        "b": results_root / TRACK_DIR_MAP["track-b"] / song_id,
    }
    rr_resolved = results_root.resolve()
    variants_root = results_root / "v2-variants" / song_id
    for check_dir in (track_dirs["a"], track_dirs["b"], variants_root):
        if not check_dir.resolve().is_relative_to(rr_resolved):
            raise ValueError("Invalid song_id")
    report_paths = {key: directory / "report.json" for key, directory in track_dirs.items()}
    if not any(path.is_file() for path in report_paths.values()):
        raise FileNotFoundError(f"Song not found: {song_id}")

    now_iso = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

    # Phase 1: load and prepare all Track A/B report updates & MusicXML updates before writing anything
    prepared_reports: list[tuple[Path, dict]] = []
    prepared_xmls: list[tuple[Path, str]] = []
    for report_path in report_paths.values():
        if not report_path.is_file():
            continue

        data = json.loads(report_path.read_text(encoding="utf-8"))
        if "sort_ts" not in data or data["sort_ts"] is None:
            data["sort_ts"] = report_path.stat().st_mtime
        data["title"] = clean
        data["custom_title"] = True
        data["title_updated_at"] = now_iso
        prepared_reports.append((report_path, data))

        for musicxml_path in report_path.parent.glob("*.musicxml"):
            prepared_xmls.append((musicxml_path, clean))

    # variants_root already validated above
    if variants_root.is_dir():
        for vdir in variants_root.iterdir():
            if not vdir.is_dir():
                continue

            vrep_path = vdir / "report.json"
            vrep = {}
            if vrep_path.is_file():
                try:
                    vrep = json.loads(vrep_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    vrep = {}

            profile = str(vrep.get("profile") or vdir.name.split("__", 1)[0])
            label = (profile_labels or {}).get(profile, profile)
            variant_title = f"{clean} — {label}"

            if vrep_path.is_file():
                vrep["title"] = variant_title
                vrep["custom_title"] = True
                prepared_reports.append((vrep_path, vrep))

            for musicxml_path in vdir.glob("*.musicxml"):
                prepared_xmls.append((musicxml_path, variant_title))

    # Phase 2: commit all atomic writes only after Phase 1 succeeded without error
    for rpath, payload in prepared_reports:
        _atomic_write_json(rpath, payload)
    for xml_path, title_text in prepared_xmls:
        update_musicxml_titles(xml_path, title_text)

    pdf_cache = results_root / "v2-lyrics" / song_id / "pdf_cache"
    if pdf_cache.is_dir():
        for pdf_path in pdf_cache.glob("*.pdf"):
            try:
                pdf_path.unlink()
            except OSError:
                pass

    return clean
