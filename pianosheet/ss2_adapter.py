"""SheetSage2 adapter: cached/subprocess inference and SongBlueprint loader."""
from __future__ import annotations

import hashlib
import json
import os
import statistics
import subprocess
from collections import Counter
from pathlib import Path

from pianosheet.chords import (
    normalize_mode,
    parse_harte_chord,
    respell_root_in_key,
    spell_midi_in_key,
    spell_pc_name_in_key,
)
from pianosheet.common import (
    VOCAL_OCTAVE_AUTO_THRESHOLD,
    ChordEvent,
    MeasureInfo,
    PianoSheetError,
    ScoreNote,
    SectionMarker,
    SongBlueprint,
    detect_torch_device,
    get_python_exe,
    get_ss2_snapshot_dir,
    subprocess_text_kwargs,
    validate_song_id,
)

SECTION_DISPLAY_NAMES: dict[str, str] = {
    "intro": "Intro",
    "verse": "Verse",
    "pre-chorus": "Pre-Chorus",
    "chorus": "Chorus",
    "bridge": "Bridge",
    "interlude": "Interlude",
    "solo": "Solo",
    "outro": "Outro",
}


def _audio_fingerprint(audio_path: Path) -> str:
    """Fast deterministic fingerprint (size + head/tail 64KB SHA-256) to detect replaced audio."""
    st = audio_path.stat()
    h = hashlib.sha256()
    h.update(str(st.st_size).encode("ascii"))
    h.update(b"\0")
    chunk = 65536
    with audio_path.open("rb") as f:
        h.update(f.read(chunk))
        if st.st_size > chunk:
            f.seek(max(0, st.st_size - chunk))
            h.update(f.read(chunk))
    return h.hexdigest()[:16]


def run_sheetsage2(
    audio_path: Path,
    ss2_dir: Path,
    timeout_s: int = 1800,
    *,
    force: bool = False,
) -> Path:
    """Reuse cached SheetSage2 outputs if complete and audio fingerprint matches, otherwise invoke .venv-sheetsage2."""
    fp_file = ss2_dir / ".audio_fp"
    cur_fp = _audio_fingerprint(audio_path) if audio_path.is_file() else ""
    if (
        not force
        and (ss2_dir / "events.json").is_file()
        and (ss2_dir / "playback.json").is_file()
        and cur_fp
        and fp_file.is_file()
        and fp_file.read_text(encoding="utf-8").strip() == cur_fp
    ):
        return ss2_dir
    py_exe = get_python_exe("sheetsage2")
    ss2_snap = get_ss2_snapshot_dir()
    if not py_exe.is_file():
        raise PianoSheetError(f"SheetSage2 venv missing: {py_exe}")
    if not (ss2_snap / "infer.py").is_file():
        raise PianoSheetError(f"SheetSage2 snapshot missing: {ss2_snap / 'infer.py'}")
    if not audio_path.is_file():
        raise PianoSheetError(f"Audio file missing: {audio_path}")

    ss2_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(py_exe),
        "infer.py",
        str(audio_path.resolve()),
        "--output",
        str(ss2_dir.resolve()),
        "--device",
        detect_torch_device("auto"),
    ]
    if os.environ.get("HF_HUB_OFFLINE") == "1":
        cmd.append("--local-files-only")
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(
        cmd,
        cwd=str(ss2_snap),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        **subprocess_text_kwargs(),
    )
    if proc.returncode != 0 or not (ss2_dir / "events.json").is_file():
        tail = (proc.stderr or "").strip()[-1500:]
        raise PianoSheetError(f"SheetSage2 inference failed (exit={proc.returncode}): {tail}")
    if cur_fp:
        try:
            fp_file.write_text(cur_fp, encoding="utf-8")
        except OSError:
            pass
    return ss2_dir


def _read_lab_intervals(path: Path) -> list[tuple[float, float, str]]:
    if not path.is_file():
        return []
    rows: list[tuple[float, float, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.strip().split("\t")
        if len(parts) >= 3:
            try:
                s, e = float(parts[0]), float(parts[1])
            except ValueError:
                continue
            if e > s:
                rows.append((s, e, parts[2].strip()))
    return rows


def _parse_meter(events: list[dict], ss2_dir: Path) -> tuple[int, int]:
    counts: Counter[tuple[int, int]] = Counter()
    for e in events:
        meter = (e.get("values") or {}).get("rhythm", {}).get("meter")
        if isinstance(meter, list) and len(meter) == 2:
            counts[(int(meter[0]), int(meter[1]))] += 1
    if counts:
        return counts.most_common(1)[0][0]
    beat_lab = ss2_dir / "beat.lab"
    if beat_lab.is_file():
        for line in beat_lab.read_text(encoding="utf-8").splitlines():
            parts = line.strip().split("\t")
            if len(parts) >= 4:
                try:
                    counts[(int(parts[2]), int(parts[3]))] += 1
                except ValueError:
                    continue
        if counts:
            return counts.most_common(1)[0][0]
    return (4, 4)


def _parse_key(events: list[dict], ss2_dir: Path) -> tuple[str, str]:
    intervals = _read_lab_intervals(ss2_dir / "key.lab")
    if intervals:
        dur_by_key: dict[str, float] = {}
        for s, e, label in intervals:
            if label and label != "N":
                dur_by_key[label] = dur_by_key.get(label, 0.0) + (e - s)
        if dur_by_key:
            best = max(dur_by_key.items(), key=lambda kv: (kv[1], kv[0]))[0]
            return _split_key_label(best)
    for e in events:
        k = (e.get("values") or {}).get("key")
        if k:
            return _split_key_label(str(k))
    return ("C", "major")


def _split_key_label(raw: str) -> tuple[str, str]:
    s = raw.strip()
    if ":" in s:
        tonic, mode = s.split(":", 1)
    elif " " in s:
        tonic, mode = s.split(" ", 1)
    else:
        tonic, mode = s, "major"
    return tonic.strip(), normalize_mode(mode)


def _format_section(raw: str) -> str:
    key = raw.strip().lower()
    if key in SECTION_DISPLAY_NAMES:
        return SECTION_DISPLAY_NAMES[key]
    return raw.strip().replace("-", " ").title()


def _best_structure(start_s: float, end_s: float, structs: list[tuple[float, float, str]]) -> str:
    best_label = ""
    best_overlap = 0.0
    for ss, se, label in structs:
        ov = min(end_s, se) - max(start_s, ss)
        if ov > best_overlap:
            best_overlap = ov
            best_label = label
    return best_label


def time_to_slot(t: float, measures: list[MeasureInfo]) -> int:
    """Piecewise linear map from real audio seconds to 16th-note score slot."""
    if not measures:
        return 0
    if t <= measures[0].start_s:
        m = measures[0]
        dur = max(1e-4, m.end_s - m.start_s)
        frac = (t - m.start_s) / dur
        return max(0, int(round(m.active_slot_start + frac * (m.active_slot_end - m.active_slot_start))))
    for m in measures:
        if t < m.end_s - 1e-9 or m is measures[-1]:
            dur = max(1e-4, m.end_s - m.start_s)
            frac = max(0.0, min(1.0, (t - m.start_s) / dur))
            pos = m.active_slot_start + frac * (m.active_slot_end - m.active_slot_start)
            return int(round(pos))
    return measures[-1].active_slot_end


def _find_measure_index(slot: int, measures: list[MeasureInfo]) -> int:
    for m in measures:
        if m.slot_start <= slot < m.slot_end:
            return m.index
    return measures[-1].index if measures else 0


def _build_monophonic_notes(
    raw_items: list[tuple[float, float, int]],
    measures: list[MeasureInfo],
    staff: str,
    max_slot: int,
) -> list[ScoreNote]:
    mapped: list[tuple[int, int, int]] = []
    for s, e, midi in raw_items:
        on = time_to_slot(s, measures)
        off = time_to_slot(e, measures)
        on = max(0, min(max_slot - 1, on))
        off = max(on + 1, min(max_slot, off))
        mapped.append((on, off, int(midi)))
    mapped.sort(key=lambda x: (x[0], x[2], x[1]))

    out: list[ScoreNote] = []
    for on, off, midi in mapped:
        if out and out[-1].slot_off > on:
            if out[-1].slot_on == on:
                # Keep higher pitch on identical onset (melody priority)
                if midi > out[-1].midi:
                    out[-1] = ScoreNote(on, off, midi, staff=staff, velocity=92, source="detected")
                continue
            out[-1].slot_off = on
            if out[-1].slot_off <= out[-1].slot_on:
                out.pop()
        out.append(ScoreNote(on, off, midi, staff=staff, velocity=92, source="detected"))
    return out


def _pretty_title(song_id: str) -> str:
    return song_id.replace("_", " ").replace("-", " ").title()


def load_blueprint_from_ss2(
    song_id: str,
    ss2_dir: Path,
    audio_path: Path | None = None,
    title: str | None = None,
    vocal_octave_shift: str = "auto",
) -> SongBlueprint:
    """Load SheetSage2 JSON/LAB artifacts into a unified SongBlueprint."""
    validate_song_id(song_id)
    events_path = ss2_dir / "events.json"
    pb_path = ss2_dir / "playback.json"
    if not events_path.is_file() or not pb_path.is_file():
        raise PianoSheetError(f"Missing SheetSage2 artifacts in {ss2_dir}")

    events_data = json.loads(events_path.read_text(encoding="utf-8"))
    events: list[dict] = events_data.get("events", [])
    playback = json.loads(pb_path.read_text(encoding="utf-8"))

    meter_num, meter_den = _parse_meter(events, ss2_dir)
    key_tonic, key_mode = _parse_key(events, ss2_dir)
    structs = _read_lab_intervals(ss2_dir / "structure.lab")

    raw_measures = playback.get("measures", [])
    if not raw_measures:
        raise PianoSheetError(f"No measures found in {pb_path}")

    measures: list[MeasureInfo] = []
    sections: list[SectionMarker] = []
    prev_struct = ""
    for rm in raw_measures:
        idx = int(rm["index"])
        s, e = float(rm["start"]), float(rm["end"])
        s_start = int(round(float(rm["score_start"]) * 16))
        s_end = int(round(float(rm["score_end"]) * 16))
        lead_r = int(round(float(rm.get("leading_rest", 0.0)) * 16))
        trail_r = int(round(float(rm.get("trailing_rest", 0.0)) * 16))
        bar_slots = max(1, s_end - s_start)
        primary_slots = meter_num * (16 // max(1, meter_den))
        if bar_slots == primary_slots:
            m_num, m_den = meter_num, meter_den
        elif bar_slots % 4 == 0:
            m_num, m_den = bar_slots // 4, 4
        elif bar_slots % 2 == 0:
            m_num, m_den = bar_slots // 2, 8
        else:
            m_num, m_den = bar_slots, 16
        label = _best_structure(s, e, structs)
        m_info = MeasureInfo(
            index=idx,
            start_s=s,
            end_s=e,
            slot_start=s_start,
            slot_end=max(s_start + 1, s_end),
            leading_rest_slots=max(0, lead_r),
            trailing_rest_slots=max(0, trail_r),
            meter_num=m_num,
            meter_den=m_den,
            structure=label,
        )
        measures.append(m_info)
        if label and label != prev_struct:
            sections.append(SectionMarker(measure_index=idx, label=_format_section(label)))
            prev_struct = label

    full_bpms = [
        m.local_bpm
        for m in measures
        if m.leading_rest_slots == 0 and m.trailing_rest_slots == 0 and (m.end_s - m.start_s) > 0.2
    ]
    bpm = round(float(statistics.median(full_bpms)), 1) if full_bpms else 120.0
    max_slot = measures[-1].slot_end

    # Collect vocal (track 0) and instrumental (track 1) melody events
    voc_raw: list[tuple[float, float, int]] = []
    ins_raw: list[tuple[float, float, int]] = []
    for e in events:
        t0 = float(e["time"])
        for note in (e.get("values") or {}).get("melody", ()):
            t1 = float(note["end_time"])
            if t1 <= t0:
                continue
            pitch_midi = int(note["pitch"])
            if int(note.get("track", 0)) == 0:
                voc_raw.append((t0, t1, pitch_midi))
            else:
                ins_raw.append((t0, t1, pitch_midi))

    vocal_notes = _build_monophonic_notes(voc_raw, measures, staff="Vocal", max_slot=max_slot)
    ins_notes = _build_monophonic_notes(ins_raw, measures, staff="RH", max_slot=max_slot)

    # Apply vocal octave normalization (never shift ins_notes)
    shift = 0
    if vocal_octave_shift == "auto":
        if vocal_notes:
            med_pitch = statistics.median(n.midi for n in vocal_notes)
            if med_pitch > VOCAL_OCTAVE_AUTO_THRESHOLD:
                shift = -12
    elif vocal_octave_shift in {"-12", "0", "12"}:
        shift = int(vocal_octave_shift)
    else:
        raise PianoSheetError(f"Unsupported vocal_octave_shift: {vocal_octave_shift!r}")

    if shift != 0:
        for n in vocal_notes:
            n.midi = max(21, min(108, n.midi + shift))
            n.source = "inferred"
            n.reason = f"vocal_octave_shift({shift:+d})"

    # Spell all melody notes cleanly in key
    for n in vocal_notes:
        n.spelling = spell_midi_in_key(n.midi, key_tonic, key_mode)
    for n in ins_notes:
        n.spelling = spell_midi_in_key(n.midi, key_tonic, key_mode)

    # Parse chord.lab and snap near downbeats
    chords: list[ChordEvent] = []
    downbeat_slots = {m.active_slot_start for m in measures}
    for cs, ce, sym in _read_lab_intervals(ss2_dir / "chord.lab"):
        slot = time_to_slot(cs, measures)
        # Snap to nearest measure downbeat if within 1 slot
        for db in downbeat_slots:
            if abs(slot - db) <= 1:
                slot = db
                break
        slot = max(0, min(max_slot - 1, slot))
        m_idx = _find_measure_index(slot, measures)
        parsed = parse_harte_chord(sym, key_tonic=key_tonic, key_mode=key_mode)
        if parsed.is_rest:
            respec_root, respec_bass = "N", None
        else:
            respec_root = respell_root_in_key(parsed.root_name, key_tonic, key_mode)
            respec_bass = (
                spell_pc_name_in_key(parsed.bass_pc, key_tonic, key_mode)
                if parsed.bass_name is not None
                else None
            )
            if respec_bass == respec_root:
                respec_bass = None
        # Deduplicate identical consecutive chord symbols in the same measure
        if (
            chords
            and chords[-1].measure_index == m_idx
            and chords[-1].respec_root == respec_root
            and chords[-1].chord.music21_kind == parsed.music21_kind
            and chords[-1].respec_bass == respec_bass
        ):
            continue
        chords.append(
            ChordEvent(
                slot=slot,
                measure_index=m_idx,
                chord=parsed,
                respec_root=respec_root,
                respec_bass=respec_bass,
                source="detected",
            )
        )

    return SongBlueprint(
        song_id=song_id,
        title=title or _pretty_title(song_id),
        audio_path=audio_path,
        bpm=bpm,
        meter_num=meter_num,
        meter_den=meter_den,
        key_tonic=key_tonic,
        key_mode=key_mode,
        measures=measures,
        vocal_notes=vocal_notes,
        ins_notes=ins_notes,
        chords=chords,
        sections=sections,
        vocal_octave_shift=shift,
        metadata={
            "source": "sheetsage2",
            "ss2_dir": str(ss2_dir),
            "n_measures": len(measures),
            "n_vocal_notes": len(vocal_notes),
            "n_ins_notes": len(ins_notes),
            "n_chords": len(chords),
            "n_slash_chords": sum(1 for c in chords if c.respec_bass is not None),
        },
    )
