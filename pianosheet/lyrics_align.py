"""Orchestrator and persistence helpers for PianoSheet lyrics alignment."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from typing import Callable

from pianosheet.common import (
    LYRICS_VENV_PYTHON,
    MeasureInfo,
    PianoSheetError,
    REPO_ROOT,
    ScoreNote,
)
from pianosheet.lyrics_dp import align_syllables_to_notes_dp, build_cue_phrases
from pianosheet.lyrics_parse import parse_lyrics_input
from pianosheet.piano_sep import extract_practice_stems
from pianosheet.simplify import resolve_song_sources
from pianosheet.ss2_adapter import load_blueprint_from_ss2

_LOCK_GUARD = threading.Lock()
_SONG_LOCKS: dict[str, threading.Lock] = {}

_FORBIDDEN_SYLLABLE_KEYS = ("note_index", "extend_to_slot", "beat_slot")


def _get_song_lock(song_id: str) -> threading.Lock:
    with _LOCK_GUARD:
        lock = _SONG_LOCKS.get(song_id)
        if lock is None:
            lock = threading.Lock()
            _SONG_LOCKS[song_id] = lock
        return lock


def lyrics_path(song_id: str, results_root: Path) -> Path:
    """Return canonical path `results_root / 'v2-lyrics' / song_id / 'lyrics.json'`."""
    return results_root / "v2-lyrics" / song_id / "lyrics.json"


def load_lyrics(song_id: str, results_root: Path) -> dict | None:
    """Load `lyrics.json` if it exists, otherwise return None."""
    path = lyrics_path(song_id, results_root)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PianoSheetError(f"Failed reading {path}: {exc}") from exc


def save_lyrics_atomic(song_id: str, data: dict, results_root: Path) -> dict:
    """Atomically persist `lyrics.json` via `*.tmp` + `os.replace`."""
    path = lyrics_path(song_id, results_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, path)
    return data


def recompute_cue_phrases(data: dict) -> list[dict]:
    """Recompute beat-aligned `cue_phrases` from a lyrics JSON document."""
    return build_cue_phrases(data.get("lines", []), data.get("syllables", []))


def _strip_forbidden_fields(syl: dict) -> dict:
    return {k: v for k, v in syl.items() if k not in _FORBIDDEN_SYLLABLE_KEYS}


def _frozen_stanza_ids(data: dict) -> set[str]:
    frozen: set[str] = set()
    for st in data.get("stanzas", ()):
        if st.get("locked") is True and st.get("id"):
            frozen.add(str(st["id"]))
    for sy in data.get("syllables", ()):
        if sy.get("locked") is True and sy.get("stanza_id"):
            frozen.add(str(sy["stanza_id"]))
    return frozen


def merge_locked_stanzas(old_data: dict | None, new_data: dict) -> dict:
    """Freeze any stanza with `locked=True` or containing any syllable with `locked=True`.

    Preserves the old stanza, its lines, and its syllables verbatim in place of the
    corresponding new stanza (matched by `id`, or `(source_idx, occurrence)`), while
    updating unlocked stanzas and recomputing `cue_phrases`.
    """
    if not old_data:
        merged = dict(new_data)
        merged["syllables"] = [_strip_forbidden_fields(s) for s in merged.get("syllables", ())]
        merged["cue_phrases"] = recompute_cue_phrases(merged)
        return merged

    frozen_ids = _frozen_stanza_ids(old_data)
    if not frozen_ids:
        merged = dict(new_data)
        merged["syllables"] = [_strip_forbidden_fields(s) for s in merged.get("syllables", ())]
        merged["cue_phrases"] = recompute_cue_phrases(merged)
        return merged

    old_stanzas = list(old_data.get("stanzas", ()))
    old_lines = list(old_data.get("lines", ()))
    old_syls = [_strip_forbidden_fields(s) for s in old_data.get("syllables", ())]

    old_lines_by_st: dict[str, list[dict]] = {}
    for ln in old_lines:
        sid = str(ln.get("stanza_id", ""))
        if sid in frozen_ids:
            old_lines_by_st.setdefault(sid, []).append(dict(ln))

    old_syls_by_st: dict[str, list[dict]] = {}
    for sy in old_syls:
        sid = str(sy.get("stanza_id", ""))
        if sid in frozen_ids:
            old_syls_by_st.setdefault(sid, []).append(dict(sy))

    frozen_st_by_id: dict[str, dict] = {
        str(st["id"]): dict(st) for st in old_stanzas if str(st.get("id", "")) in frozen_ids
    }
    frozen_by_source: dict[int, list[dict]] = {}
    for st in old_stanzas:
        if str(st.get("id", "")) in frozen_ids and st.get("source_idx") is not None:
            frozen_by_source.setdefault(int(st["source_idx"]), []).append(dict(st))

    new_stanzas = list(new_data.get("stanzas", ()))
    new_lines = list(new_data.get("lines", ()))
    new_syls = [_strip_forbidden_fields(s) for s in new_data.get("syllables", ())]

    new_lines_by_st: dict[str, list[dict]] = {}
    for ln in new_lines:
        new_lines_by_st.setdefault(str(ln.get("stanza_id", "")), []).append(dict(ln))

    new_syls_by_st: dict[str, list[dict]] = {}
    for sy in new_syls:
        new_syls_by_st.setdefault(str(sy.get("stanza_id", "")), []).append(dict(sy))

    used_frozen: set[str] = set()
    out_stanzas: list[dict] = []
    out_lines: list[dict] = []
    out_syls: list[dict] = []

    for nst in new_stanzas:
        nid = str(nst.get("id", ""))
        replacement: dict | None = None
        if nid in frozen_st_by_id and nid not in used_frozen:
            replacement = frozen_st_by_id[nid]
        elif nst.get("source_idx") is not None:
            cands = frozen_by_source.get(int(nst["source_idx"]), [])
            for cand in cands:
                cid = str(cand.get("id", ""))
                if cid not in used_frozen:
                    replacement = cand
                    break

        if replacement is not None:
            rid = str(replacement["id"])
            used_frozen.add(rid)
            out_stanzas.append(replacement)
            out_lines.extend(old_lines_by_st.get(rid, ()))
            out_syls.extend(old_syls_by_st.get(rid, ()))
        else:
            out_stanzas.append(dict(nst))
            out_lines.extend(new_lines_by_st.get(nid, ()))
            out_syls.extend(new_syls_by_st.get(nid, ()))

    # Keep any remaining frozen stanzas that had no counterpart in the new alignment
    for st in old_stanzas:
        sid = str(st.get("id", ""))
        if sid in frozen_ids and sid not in used_frozen:
            used_frozen.add(sid)
            out_stanzas.append(dict(st))
            out_lines.extend(old_lines_by_st.get(sid, ()))
            out_syls.extend(old_syls_by_st.get(sid, ()))

    out_syls.sort(key=lambda s: (float(s.get("start_s", 0.0)), int(s.get("slot_on", 0))))
    merged = dict(new_data)
    merged["stanzas"] = out_stanzas
    merged["lines"] = out_lines
    merged["syllables"] = out_syls
    merged["cue_phrases"] = recompute_cue_phrases(merged)
    return merged


def _resolve_vocals_path(
    song_id: str,
    sources: dict,
    log_cb: Callable[[str], None] | None = None,
) -> Path:
    candidates = [
        sources["tb_dir"] / "stems" / "vocals.mp3",
        sources["ta_dir"] / "stems" / "vocals.mp3",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand

    audio_path: Path | None = sources.get("audio_path")
    if audio_path is not None and audio_path.is_file():
        song_out = sources["tb_dir"] if sources.get("ss2_dir") is not None else sources["ta_dir"]
        if log_cb:
            log_cb(f"vocals.mp3 missing for {song_id}; running extract_practice_stems...")
        extract_practice_stems(audio_path, song_out, sep_mode="piano", force=False)
        vocals_out = song_out / "stems" / "vocals.mp3"
        if vocals_out.is_file():
            return vocals_out

    raise PianoSheetError(
        f"Could not find vocals.mp3 for song '{song_id}' and no original audio is available to separate."
    )


def _fallback_measures(bpm: float, max_end_s: float) -> list[MeasureInfo]:
    safe_bpm = max(40.0, min(240.0, float(bpm or 120.0)))
    bar_dur_s = (60.0 / safe_bpm) * 4.0
    n_bars = max(1, int(max_end_s // bar_dur_s) + 2)
    return [
        MeasureInfo(
            index=i,
            start_s=round(i * bar_dur_s, 6),
            end_s=round((i + 1) * bar_dur_s, 6),
            slot_start=i * 16,
            slot_end=(i + 1) * 16,
            leading_rest_slots=0,
            trailing_rest_slots=0,
            meter_num=4,
            meter_den=4,
        )
        for i in range(n_bars)
    ]


def _load_alignment_grid(
    song_id: str,
    sources: dict,
) -> tuple[str, list[ScoreNote], list[MeasureInfo], float]:
    """Return `(mode, vocal_notes, measures, bpm)` for `track_b` or `track_a_vad`."""
    ss2_dir: Path | None = sources.get("ss2_dir")
    if ss2_dir is not None:
        bp = load_blueprint_from_ss2(
            song_id=song_id,
            ss2_dir=ss2_dir,
            audio_path=sources.get("audio_path"),
            title=sources.get("title"),
        )
        return "track_b", bp.vocal_notes, bp.measures, float(bp.bpm)

    bpm = 120.0
    ta_report: Path | None = sources.get("ta_report")
    if ta_report is not None and ta_report.is_file():
        try:
            rep = json.loads(ta_report.read_text(encoding="utf-8"))
            if rep.get("bpm"):
                bpm = float(rep["bpm"])
        except (OSError, json.JSONDecodeError, ValueError):
            pass

    return "track_a_vad", [], _fallback_measures(bpm, max_end_s=300.0), bpm


def _run_worker_subprocess(request_payload: dict, log_cb: Callable[[str], None] | None = None) -> dict:
    if not LYRICS_VENV_PYTHON.is_file():
        raise PianoSheetError(
            f"Lyrics alignment environment not found at {LYRICS_VENV_PYTHON}. "
            "Run tools/setup_lyrics_venv.ps1 to provision .venv-lyrics."
        )

    with tempfile.TemporaryDirectory(prefix="ps_lyrics_req_") as tmp_dir:
        req_path = Path(tmp_dir) / "request.json"
        resp_path = Path(tmp_dir) / "response.json"
        req_path.write_text(json.dumps(request_payload, ensure_ascii=False), encoding="utf-8")

        cmd = [
            str(LYRICS_VENV_PYTHON),
            "-m",
            "pianosheet.lyrics_worker",
            "--request",
            str(req_path),
            "--response",
            str(resp_path),
        ]
        if log_cb:
            log_cb("Launching MMS_FA alignment worker in .venv-lyrics...")
        proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(REPO_ROOT))
        if proc.returncode != 0 or not resp_path.is_file():
            err = (proc.stderr or proc.stdout or "").strip()
            raise PianoSheetError(f"Lyrics worker failed (exit {proc.returncode}): {err}")
        return json.loads(resp_path.read_text(encoding="utf-8"))


def align_song_lyrics(
    song_id: str,
    raw_text: str,
    results_root: Path,
    source_format: str = "paste",
    language_hint: str = "auto",
    device: str = "auto",
    log_cb: Callable[[str], None] | None = None,
    worker_cmd_override: Callable | None = None,
    preserve_locked: bool = True,
) -> dict:
    """Align multilingual lyrics onto a song's vocal track and save `lyrics.json` atomically."""
    if worker_cmd_override is None and not LYRICS_VENV_PYTHON.is_file():
        raise PianoSheetError(
            f"Lyrics alignment environment not found at {LYRICS_VENV_PYTHON}. "
            "Run tools/setup_lyrics_venv.ps1 to provision .venv-lyrics."
        )

    parsed_stanzas = parse_lyrics_input(
        raw_text,
        source_format=source_format,
        language_hint=language_hint,
    )
    if not parsed_stanzas:
        raise PianoSheetError("No alignable lyrics lines found in input.")

    sources = resolve_song_sources(song_id, results_root)
    vocals_path = _resolve_vocals_path(song_id, sources, log_cb=log_cb)
    mode, vocal_notes, measures, bpm = _load_alignment_grid(song_id, sources)

    req_stanzas: list[dict] = []
    line_text_by_id: dict[str, str] = {}
    line_order_by_st: dict[int, list[str]] = {}
    for st in parsed_stanzas:
        req_lines: list[dict] = []
        lids: list[str] = []
        for l_idx, ln in enumerate(st.lines):
            lid = f"ln_{st.source_idx}_{l_idx}"
            lids.append(lid)
            line_text_by_id[lid] = ln.text
            req_lines.append(
                {
                    "id": lid,
                    "text": ln.text,
                    "lrc_start_s": ln.lrc_start_s,
                    "tokens": [
                        {
                            "surface": t.surface,
                            "align_token": t.align_token,
                            "syllabic": t.syllabic,
                            "lang": t.lang,
                        }
                        for t in ln.tokens
                    ],
                }
            )
        line_order_by_st[st.source_idx] = lids
        req_stanzas.append(
            {
                "source_idx": st.source_idx,
                "label": st.label,
                "lrc_start_s": st.lrc_start_s,
                "explicit_repeat": st.explicit_repeat,
                "lines": req_lines,
            }
        )

    request_payload = {
        "song_id": song_id,
        "vocals_path": str(vocals_path),
        "device": device,
        "language_hint": language_hint,
        "stanzas": req_stanzas,
    }

    if worker_cmd_override is not None:
        worker_out = worker_cmd_override(request_payload)
    else:
        worker_out = _run_worker_subprocess(request_payload, log_cb=log_cb)

    raw_syllables = list(worker_out.get("syllables", ()))
    raw_spans = list(worker_out.get("spans", ()))

    # Ensure Track-A fallback measures cover full aligned duration
    if mode == "track_a_vad" and raw_syllables:
        max_end = max(float(s.get("end_s", 0.0)) for s in raw_syllables)
        if not measures or measures[-1].end_s < max_end:
            measures = _fallback_measures(bpm, max_end_s=max_end + 10.0)

    # Assign canonical IDs to stanzas, lines, and syllables
    stanza_id_by_source: dict[int, str] = {}
    stanzas_out: list[dict] = []
    for pos, st in enumerate(parsed_stanzas):
        st_id = f"st_{pos}"
        stanza_id_by_source[st.source_idx] = st_id
        span_info = next((sp for sp in raw_spans if sp.get("stanza_idx") == st.source_idx), None)
        stanzas_out.append(
            {
                "id": st_id,
                "source_idx": st.source_idx,
                "label": st.label,
                "explicit_repeat": bool(st.explicit_repeat),
                "is_auto_repeat": bool(span_info.get("is_auto_repeat", False)) if span_info else False,
                "locked": False,
                "start_s": float(span_info["start_s"]) if span_info and "start_s" in span_info else None,
                "end_s": float(span_info["end_s"]) if span_info and "end_s" in span_info else None,
            }
        )

    syls_for_dp: list[dict] = []
    for i, rs in enumerate(raw_syllables):
        src_idx = int(rs.get("stanza_idx", 0))
        st_id = stanza_id_by_source.get(src_idx, f"st_{src_idx}")
        syls_for_dp.append(
            {
                "id": f"sy_{i}",
                "stanza_id": st_id,
                "line_id": str(rs.get("line_id", "")),
                "text": str(rs.get("text", "")),
                "align_token": str(rs.get("align_token", "")),
                "syllabic": str(rs.get("syllabic", "single")),
                "lang": str(rs.get("lang", "en")),
                "start_s": float(rs.get("start_s", 0.0)),
                "end_s": float(rs.get("end_s", 0.0)),
                "confidence": float(rs.get("confidence", 0.9)),
                "locked": False,
            }
        )

    aligned_syllables = [
        _strip_forbidden_fields(s)
        for s in align_syllables_to_notes_dp(syls_for_dp, vocal_notes, measures)
    ]

    syl_ids_by_line: dict[str, list[str]] = {}
    for sy in aligned_syllables:
        syl_ids_by_line.setdefault(str(sy.get("line_id", "")), []).append(str(sy["id"]))

    lines_out: list[dict] = []
    for st in parsed_stanzas:
        st_id = stanza_id_by_source[st.source_idx]
        for lid in line_order_by_st.get(st.source_idx, ()):
            lines_out.append(
                {
                    "id": lid,
                    "stanza_id": st_id,
                    "text": line_text_by_id.get(lid, ""),
                    "syllable_ids": syl_ids_by_line.get(lid, []),
                }
            )

    new_doc: dict = {
        "version": 1,
        "revision": 1,
        "song_id": song_id,
        "mode": mode,
        "source_format": source_format,
        "language_hint": language_hint,
        "device_used": str(worker_out.get("device_used", device)),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "stanzas": stanzas_out,
        "lines": lines_out,
        "syllables": aligned_syllables,
        "cue_phrases": [],
    }
    new_doc["cue_phrases"] = recompute_cue_phrases(new_doc)

    lock = _get_song_lock(song_id)
    with lock:
        old_doc = load_lyrics(song_id, results_root)
        if old_doc is not None:
            next_rev = int(old_doc.get("revision", 1)) + 1
            if preserve_locked:
                final_doc = merge_locked_stanzas(old_doc, new_doc)
            else:
                final_doc = new_doc
            final_doc["revision"] = next_rev
            final_doc["version"] = 1
        else:
            final_doc = new_doc
        save_lyrics_atomic(song_id, final_doc, results_root)
    return final_doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Align lyrics onto a PianoSheet song")
    parser.add_argument("--song-id", required=True, help="Song identifier")
    parser.add_argument("--lyrics-file", required=True, help="Path to lyrics text or LRC file")
    parser.add_argument("--results-root", default=str(REPO_ROOT / "results"), help="Results directory")
    parser.add_argument("--format", default="paste", choices=["paste", "lrc", "txt"], dest="source_format")
    parser.add_argument("--lang", default="auto", dest="language_hint")
    parser.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"])
    parser.add_argument("--no-preserve-locked", action="store_true")
    args = parser.parse_args(argv)

    text = Path(args.lyrics_file).read_text(encoding="utf-8")
    doc = align_song_lyrics(
        song_id=args.song_id,
        raw_text=text,
        results_root=Path(args.results_root),
        source_format=args.source_format,
        language_hint=args.language_hint,
        device=args.device,
        preserve_locked=not args.no_preserve_locked,
        log_cb=print,
    )
    print(
        f"Aligned {len(doc['syllables'])} syllables across {len(doc['stanzas'])} stanzas "
        f"(mode={doc['mode']}, rev={doc['revision']}, device={doc['device_used']})."
    )
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
