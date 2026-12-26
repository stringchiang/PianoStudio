"""Shared zero-werkzeug score asset path resolution, sync-map synthesis, and lyrics injection."""
from __future__ import annotations

import json
from pathlib import Path

TRACK_DIR_MAP = {"track-a": "v2-track-a", "track-b": "v2-track-b"}


def _is_valid_segment(seg: str) -> bool:
    return bool(seg) and "\x00" not in seg and "/" not in seg and "\\" not in seg and ".." not in seg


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


def _read_variant_solo_source(song_id: str, variant_key: str, results_root: Path) -> str | None:
    rep_path = _safe_variant_path(song_id, variant_key, "report.json", results_root)
    if rep_path is None:
        return None
    try:
        rep = json.loads(rep_path.read_text(encoding="utf-8"))
        val = rep.get("solo_source")
        return str(val) if val else None
    except (OSError, json.JSONDecodeError):
        return None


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
        if variant_key.startswith(("solo_novice__", "solo_beginner__")):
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

    solo_source = (
        _read_variant_solo_source(song_id, variant_key, results_root)
        if (track_key == "variants" and variant_key)
        else None
    )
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
    return inject_lyrics_into_musicxml(
        xml_bytes,
        lyrics_data,
        view_kind,
        sync_map=smap,
        solo_source=eff_solo,
    )
