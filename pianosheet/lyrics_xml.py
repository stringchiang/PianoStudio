"""Canonical MusicXML lyric injector for PianoSheet.

Single injection path shared by OSMD viewer rendering and MuseScore PDF exports:
- Base cached MusicXML files remain strictly lyrics-free on disk.
- `<lyric>` tags are emitted ONLY on:
    * `b_leadsheet` when `grid_source == "track_b"`
    * `b_piano` (`Vocal` part only) when `grid_source == "track_b"`
    * `variant_solo` when `grid_source == "track_b"` and `solo_source == "track_b_vocal"`
      (monotonic DP remap onto RH `staff == "1"` note slots by `slot_on`)
- `<direction id="ps-lyric-cue-<line_id>" placement="above"><direction-type><words>...</words></direction-type><staff>1</staff></direction>`
  is emitted above `staff == "1"` on:
    * `a_piano`
    * `accomp`
    * Any `track_a_vad` or `track_a_topline` score
"""
from __future__ import annotations

import xml.etree.ElementTree as ET

from pianosheet.common import SLOTS_PER_BEAT

CJK_FONT_FAMILY = (
    "Microsoft JhengHei, Noto Sans CJK TC, Noto Sans CJK JP, Noto Sans CJK KR, Malgun Gothic, sans-serif"
)

VALID_VIEW_KINDS = frozenset({"b_leadsheet", "b_piano", "variant_solo", "a_piano", "accomp"})
VALID_SYLLABIC = frozenset({"single", "begin", "middle", "end"})
CUE_ID_PREFIX = "ps-lyric-cue-"


def _local_tag(tag: str) -> str:
    if tag.startswith("{"):
        return tag.split("}", 1)[1]
    return tag


def _get_namespace(root: ET.Element) -> str:
    if root.tag.startswith("{"):
        return root.tag.split("}", 1)[0][1:]
    return ""


def _qtag(ns: str, name: str) -> str:
    return f"{{{ns}}}{name}" if ns else name


def _find_child(el: ET.Element, name: str) -> ET.Element | None:
    for ch in el:
        if _local_tag(ch.tag) == name:
            return ch
    return None


def _find_children(el: ET.Element, name: str) -> list[ET.Element]:
    return [ch for ch in el if _local_tag(ch.tag) == name]


def _int_text(el: ET.Element | None, default: int = 0) -> int:
    if el is None or el.text is None:
        return default
    try:
        return int(round(float(el.text.strip())))
    except ValueError:
        return default


def _note_pitch_midi(note_el: ET.Element) -> int | None:
    pitch_el = _find_child(note_el, "pitch")
    if pitch_el is None:
        return None
    step_el = _find_child(pitch_el, "step")
    oct_el = _find_child(pitch_el, "octave")
    if step_el is None or oct_el is None or not step_el.text or not oct_el.text:
        return None
    semis = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}.get(step_el.text.strip().upper())
    if semis is None:
        return None
    alter = _int_text(_find_child(pitch_el, "alter"), 0)
    octave = _int_text(oct_el, 4)
    return (octave + 1) * 12 + semis + alter


def extract_xml_note_slots(
    root: ET.Element,
    target_part_idx: int,
    staff_filter: str | None = None,
) -> list[dict]:
    """Extract chronological pitched note slots from a MusicXML `<part>`.

    Properly tracks `<divisions>`, `<backup>`, `<forward>`, skips `<grace/>` notes,
    and treats `<chord/>` tones as simultaneous with the preceding notehead without
    advancing the cursor or duplicating the slot.
    """
    parts = _find_children(root, "part")
    if target_part_idx < 0 or target_part_idx >= len(parts):
        return []
    part = parts[target_part_idx]
    measures = _find_children(part, "measure")

    divisions = 1
    abs_measure_slot_base = 0
    results: list[dict] = []

    for m_idx, measure_el in enumerate(measures):
        cursor_div = 0
        max_cursor_div = 0
        last_note_start_div = 0
        last_note_dur_div = 0

        for child in measure_el:
            tag = _local_tag(child.tag)
            if tag == "attributes":
                div_el = _find_child(child, "divisions")
                if div_el is not None:
                    divisions = max(1, _int_text(div_el, divisions))
            elif tag == "backup":
                dur = _int_text(_find_child(child, "duration"), 0)
                cursor_div = max(0, cursor_div - dur)
            elif tag == "forward":
                dur = _int_text(_find_child(child, "duration"), 0)
                cursor_div += dur
                if cursor_div > max_cursor_div:
                    max_cursor_div = cursor_div
            elif tag == "note":
                if _find_child(child, "grace") is not None:
                    continue
                is_chord = _find_child(child, "chord") is not None
                dur = _int_text(_find_child(child, "duration"), 0)
                if is_chord:
                    start_div = last_note_start_div
                    eff_dur = dur if dur > 0 else last_note_dur_div
                else:
                    start_div = cursor_div
                    eff_dur = dur
                    last_note_start_div = start_div
                    last_note_dur_div = dur
                    cursor_div += dur
                    if cursor_div > max_cursor_div:
                        max_cursor_div = cursor_div

                # Skip rests and secondary chord tones as lyric anchor slots,
                # while updating top_pitch_midi on the primary chord column slot.
                if is_chord:
                    ch_midi = _note_pitch_midi(child)
                    staff_el = _find_child(child, "staff")
                    staff_val = staff_el.text.strip() if (staff_el is not None and staff_el.text) else "1"
                    voice_el = _find_child(child, "voice")
                    voice_val = voice_el.text.strip() if (voice_el is not None and voice_el.text) else "1"
                    if ch_midi is not None and results:
                        for prev_s in reversed(results):
                            if prev_s["measure_index"] == m_idx and prev_s["staff"] == staff_val and prev_s["voice"] == voice_val and prev_s["measure_slot_on"] == int(round((start_div / divisions) * SLOTS_PER_BEAT)):
                                cur_top = prev_s.get("top_pitch_midi")
                                if cur_top is None or ch_midi > cur_top:
                                    prev_s["top_pitch_midi"] = ch_midi
                                break
                    continue
                if _find_child(child, "rest") is not None:
                    continue

                staff_el = _find_child(child, "staff")
                staff_val = staff_el.text.strip() if (staff_el is not None and staff_el.text) else "1"
                if staff_filter is not None and staff_val != str(staff_filter):
                    continue

                voice_el = _find_child(child, "voice")
                voice_val = voice_el.text.strip() if (voice_el is not None and voice_el.text) else "1"
                tie_els = _find_children(child, "tie")
                is_tie_continuation = any(t.attrib.get("type") == "stop" for t in tie_els)

                m_slot_on = int(round((start_div / divisions) * SLOTS_PER_BEAT))
                m_slot_off = int(round(((start_div + eff_dur) / divisions) * SLOTS_PER_BEAT))
                slot_on = abs_measure_slot_base + m_slot_on
                slot_off = abs_measure_slot_base + max(m_slot_on + 1 if eff_dur > 0 else m_slot_on, m_slot_off)
                pm = _note_pitch_midi(child)

                results.append(
                    {
                        "element": child,
                        "measure_el": measure_el,
                        "measure_index": m_idx,
                        "slot_on": slot_on,
                        "slot_off": slot_off,
                        "measure_slot_on": m_slot_on,
                        "duration_div": eff_dur,
                        "voice": voice_val,
                        "staff": staff_val,
                        "is_tie_continuation": is_tie_continuation,
                        "is_chord": False,
                        "pitch_midi": pm,
                        "top_pitch_midi": pm,
                    }
                )

        measure_slots = int(round((max_cursor_div / divisions) * SLOTS_PER_BEAT))
        abs_measure_slot_base += measure_slots

    return results


def _find_vocal_part_idx(root: ET.Element) -> int:
    part_list = _find_child(root, "part-list")
    if part_list is not None:
        score_parts = _find_children(part_list, "score-part")
        for idx, sp in enumerate(score_parts):
            name_el = _find_child(sp, "part-name")
            if name_el is not None and name_el.text:
                lname = name_el.text.strip().lower()
                if "vocal" in lname or "melody" in lname:
                    return idx
    return 0


def _strip_existing_lyrics_and_cues(root: ET.Element) -> None:
    for part in _find_children(root, "part"):
        for measure in _find_children(part, "measure"):
            to_remove_dirs = [
                d
                for d in _find_children(measure, "direction")
                if d.attrib.get("id", "").startswith(CUE_ID_PREFIX)
            ]
            for d in to_remove_dirs:
                measure.remove(d)
            for note in _find_children(measure, "note"):
                for lyr in _find_children(note, "lyric"):
                    note.remove(lyr)


def _attach_lyric(note_el: ET.Element, syl: dict, ns: str) -> None:
    lyr = ET.SubElement(note_el, _qtag(ns, "lyric"), {"number": "1"})
    syllabic = str(syl.get("syllabic") or "single").strip().lower()
    if syllabic not in VALID_SYLLABIC:
        syllabic = "single"
    syl_el = ET.SubElement(lyr, _qtag(ns, "syllabic"))
    syl_el.text = syllabic
    text_el = ET.SubElement(lyr, _qtag(ns, "text"), {"font-family": CJK_FONT_FAMILY})
    text_el.text = str(syl.get("text", ""))
    if bool(syl.get("extend", False)):
        ET.SubElement(lyr, _qtag(ns, "extend"))


def _dedupe_slots_by_onset(slots: list[dict]) -> list[dict]:
    """Keep one primary anchor note per distinct `slot_on`, preferring voice `'1'` and highest top pitch."""
    by_onset: dict[int, dict] = {}
    for s in slots:
        on = int(s["slot_on"])
        prev = by_onset.get(on)
        if prev is None:
            by_onset[on] = s
        else:
            prev_key = (1 if prev.get("voice") == "1" else 0, prev.get("top_pitch_midi") or -1)
            cur_key = (1 if s.get("voice") == "1" else 0, s.get("top_pitch_midi") or -1)
            if cur_key > prev_key:
                by_onset[on] = s
    return [by_onset[k] for k in sorted(by_onset)]


def _match_syllables_direct(syllables: list[dict], slots: list[dict]) -> list[tuple[dict, dict]]:
    """Monotonically match syllables to Vocal/Melody note slots, leaving ins_notes bars clean."""
    eligible = _dedupe_slots_by_onset([s for s in slots if not s["is_tie_continuation"]])
    if not syllables or not eligible:
        return []

    by_measure: dict[int, list[dict]] = {}
    for s in eligible:
        by_measure.setdefault(int(s["measure_index"]), []).append(s)

    pairs: list[tuple[dict, dict]] = []
    used_indices: set[int] = set()
    slot_idx_map = {id(s): i for i, s in enumerate(eligible)}
    last_global_idx = -1

    for syl in syllables:
        target_m = syl.get("measure_index")
        target_slot = syl.get("slot_on")
        if target_slot is None:
            continue
        target_slot_i = int(target_slot)

        chosen: dict | None = None
        # 1. Exact or near match inside the syllable's own measure
        if target_m is not None:
            cand_list = [
                s
                for s in by_measure.get(int(target_m), [])
                if slot_idx_map[id(s)] > last_global_idx and slot_idx_map[id(s)] not in used_indices
            ]
            if cand_list:
                best = min(cand_list, key=lambda s: abs(int(s["slot_on"]) - target_slot_i))
                if abs(int(best["slot_on"]) - target_slot_i) <= 4:
                    chosen = best

        # 2. Small barline-rounding fallback (within 2 slots globally)
        if chosen is None:
            cand_list = [
                s
                for i, s in enumerate(eligible)
                if i > last_global_idx and i not in used_indices and abs(int(s["slot_on"]) - target_slot_i) <= 2
            ]
            if cand_list:
                chosen = min(cand_list, key=lambda s: abs(int(s["slot_on"]) - target_slot_i))

        if chosen is not None:
            idx = slot_idx_map[id(chosen)]
            used_indices.add(idx)
            last_global_idx = idx
            pairs.append((syl, chosen))

    return pairs


def _match_syllables_dp(syllables: list[dict], slots: list[dict], max_dist_slots: int = 8) -> list[tuple[dict, dict]]:
    """Monotonic DP mapping syllables onto RH piano note slots by `slot_on`.

    Handles 8th-note re-quantized solo arrangements (`solo_novice`) and skips
    passing/accompaniment notes while preventing lyrics from drifting onto
    distant intro/interlude bars.
    """
    eligible = _dedupe_slots_by_onset([s for s in slots if not s["is_tie_continuation"]])
    m = len(syllables)
    n = len(eligible)
    if m == 0 or n == 0:
        return []

    skip_syl_cost = float(max_dist_slots) + 2.0
    skip_note_cost = 0.05

    inf = 1e18
    dp = [[inf] * (n + 1) for _ in range(m + 1)]
    bt = [[0] * (n + 1) for _ in range(m + 1)]  # 1=match, 2=skip_syl, 3=skip_note
    dp[0][0] = 0.0
    for i in range(1, m + 1):
        dp[i][0] = dp[i - 1][0] + skip_syl_cost
        bt[i][0] = 2
    for j in range(1, n + 1):
        dp[0][j] = dp[0][j - 1] + skip_note_cost
        bt[0][j] = 3

    syl_slots = [int(s["slot_on"]) if s.get("slot_on") is not None else -10_000 for s in syllables]
    note_slots = [int(s["slot_on"]) for s in eligible]

    for i in range(1, m + 1):
        s_on = syl_slots[i - 1]
        for j in range(1, n + 1):
            # Option 2: skip syllable
            best = dp[i - 1][j] + skip_syl_cost
            move = 2
            # Option 3: skip note
            c_skip_n = dp[i][j - 1] + skip_note_cost
            if c_skip_n < best:
                best = c_skip_n
                move = 3
            # Option 1: match syllable i-1 to note j-1
            if s_on >= 0:
                dist = abs(note_slots[j - 1] - s_on)
                if dist <= max_dist_slots:
                    c_match = dp[i - 1][j - 1] + float(dist)
                    if c_match < best:
                        best = c_match
                        move = 1
            dp[i][j] = best
            bt[i][j] = move

    pairs: list[tuple[dict, dict]] = []
    i, j = m, n
    while i > 0 or j > 0:
        mv = bt[i][j]
        if mv == 1:
            pairs.append((syllables[i - 1], eligible[j - 1]))
            i -= 1
            j -= 1
        elif mv == 2:
            i -= 1
        else:
            j -= 1
    pairs.reverse()
    return pairs


def _resolve_cue_measure_index(cue: dict, sync_map: dict | None, n_measures: int) -> int:
    if n_measures <= 0:
        return 0
    if sync_map and sync_map.get("measures"):
        sm_measures = sync_map["measures"]
        start_s = float(cue.get("start_s", 0.0))
        chosen_idx: int | None = None
        for sm in sm_measures:
            a = float(sm.get("audio_start_s", 0.0))
            b = float(sm.get("audio_end_s", a))
            if a - 1e-6 <= start_s <= b + 1e-6:
                chosen_idx = int(sm.get("index", 0))
                break
        if chosen_idx is None:
            if start_s < float(sm_measures[0].get("audio_start_s", 0.0)):
                chosen_idx = int(sm_measures[0].get("index", 0))
            else:
                chosen_idx = int(sm_measures[-1].get("index", n_measures - 1))
        return max(0, min(n_measures - 1, chosen_idx))
    raw_idx = int(cue.get("measure_index", 0))
    return max(0, min(n_measures - 1, raw_idx))


def _join_syllable_texts_with_line_breaks(sy_list: list[dict]) -> str:
    """Join syllables inside a measure, inserting ' / ' when line_id changes mid-measure."""
    if not sy_list:
        return ""
    line_groups: list[list[dict]] = []
    cur_lid = None
    for sy in sy_list:
        lid = str(sy.get("line_id", ""))
        if not line_groups or lid != cur_lid:
            line_groups.append([sy])
            cur_lid = lid
        else:
            line_groups[-1].append(sy)
    chunks = [_join_syllable_texts(g) for g in line_groups]
    return " / ".join(c for c in chunks if c)


def _text_display_units(ch: str) -> float:
    return 1.8 if _is_cjk_char(ch) else 1.0


def _wrap_segment_units(seg: str, max_units: float) -> list[str]:
    seg = seg.strip()
    if not seg:
        return []
    words = seg.split(" ")
    lines: list[str] = []
    cur = ""
    cur_units = 0.0
    for w in words:
        if not w:
            continue
        w_units = sum(_text_display_units(ch) for ch in w)
        if w_units > max_units:
            # Break long CJK or unspaced run at character boundary
            if cur:
                lines.append(cur)
                cur = ""
                cur_units = 0.0
            for ch in w:
                cu = _text_display_units(ch)
                if cur and cur_units + cu > max_units:
                    lines.append(cur)
                    cur = ch
                    cur_units = cu
                else:
                    cur += ch
                    cur_units += cu
            continue
        add_units = w_units + (1.0 if cur else 0.0)
        if cur and cur_units + add_units > max_units:
            lines.append(cur)
            cur = w
            cur_units = w_units
        else:
            cur = f"{cur} {w}".strip() if cur else w
            cur_units += add_units
    if cur:
        lines.append(cur)
    return lines


def _wrap_cue_text(text: str, max_units: float = 16.0) -> str:
    """Wrap cue text into short `\n`-separated lines respecting explicit ' / ' breaks."""
    segments = [p.strip() for p in text.split(" / ") if p.strip()]
    out_lines: list[str] = []
    for seg in segments:
        out_lines.extend(_wrap_segment_units(seg, max_units))
    return "\n".join(out_lines)


def _inject_cue_directions(
    root: ET.Element,
    lyrics_data: dict,
    sync_map: dict | None,
    ns: str,
) -> None:
    parts = _find_children(root, "part")
    if not parts:
        return
    measures = _find_children(parts[0], "measure")
    if not measures:
        return

    syllables = list(lyrics_data.get("syllables") or [])
    by_measure_text: dict[int, str] = {}

    if syllables:
        syls_by_m: dict[int, list[dict]] = {}
        ordered_syls = sorted(
            syllables,
            key=lambda s: (float(s.get("start_s", 0.0)), int(s.get("slot_on", 0))),
        )
        for sy in ordered_syls:
            if not str(sy.get("text", "")).strip():
                continue
            m_idx = _resolve_cue_measure_index(sy, sync_map, len(measures))
            syls_by_m.setdefault(m_idx, []).append(sy)
        for m_idx, sy_list in syls_by_m.items():
            txt = _join_syllable_texts_with_line_breaks(sy_list)
            if txt:
                by_measure_text[m_idx] = txt
    else:
        cues = list(lyrics_data.get("cue_phrases") or [])
        cues_by_m: dict[int, list[str]] = {}
        for cue in cues:
            txt = str(cue.get("text", "")).strip()
            if not txt:
                continue
            m_idx = _resolve_cue_measure_index(cue, sync_map, len(measures))
            cues_by_m.setdefault(m_idx, []).append(txt)
        for m_idx, texts in cues_by_m.items():
            by_measure_text[m_idx] = " / ".join(texts)

    for m_idx, text in sorted(by_measure_text.items()):
        measure_el = measures[m_idx]
        insert_pos = 0
        for idx, child in enumerate(measure_el):
            tag = _local_tag(child.tag)
            if tag in {"attributes", "print"} or (tag == "barline" and child.attrib.get("location") == "left"):
                insert_pos = idx + 1
            elif tag in {"note", "backup", "forward"}:
                break

        dir_el = ET.Element(
            _qtag(ns, "direction"),
            {"id": f"{CUE_ID_PREFIX}m{m_idx}", "placement": "above"},
        )
        dt_el = ET.SubElement(dir_el, _qtag(ns, "direction-type"))
        words_el = ET.SubElement(
            dt_el,
            _qtag(ns, "words"),
            {
                "font-family": CJK_FONT_FAMILY,
                "font-size": "8",
                "font-style": "italic",
            },
        )
        words_el.text = _wrap_cue_text(text)
        staff_el = ET.SubElement(dir_el, _qtag(ns, "staff"))
        staff_el.text = "1"
        measure_el.insert(insert_pos, dir_el)


def _is_cjk_char(ch: str) -> bool:
    if not ch:
        return False
    cp = ord(ch)
    return (
        0x3040 <= cp <= 0x30FF  # Hiragana / Katakana
        or 0x3400 <= cp <= 0x4DBF  # CJK Ext A
        or 0x4E00 <= cp <= 0x9FFF  # CJK Unified Ideographs
        or 0xAC00 <= cp <= 0xD7AF  # Hangul Syllables
        or 0xF900 <= cp <= 0xFAFF  # CJK Compatibility Ideographs
    )


def _join_syllable_texts(sy_list: list[dict]) -> str:
    parts: list[str] = []
    for i, sy in enumerate(sy_list):
        txt = str(sy.get("text", ""))
        if not txt:
            continue
        if i > 0 and parts:
            prev_sy = sy_list[i - 1]
            prev_txt = parts[-1]
            prev_syllabic = str(prev_sy.get("syllabic", "")).lower()
            no_space = (
                prev_syllabic in {"begin", "middle"}
                or prev_txt.endswith("-")
                or (_is_cjk_char(prev_txt[-1]) and _is_cjk_char(txt[0]))
            )
            if not no_space:
                parts.append(" ")
        parts.append(txt)
    return "".join(parts).strip()


def _derive_cues_from_syllables(lyrics_data: dict) -> list[dict]:
    cues = list(lyrics_data.get("cue_phrases") or [])
    if cues:
        return cues
    grouped: dict[str, list[dict]] = {}
    for sy in lyrics_data.get("syllables") or []:
        lid = str(sy.get("line_id", "ln_0"))
        grouped.setdefault(lid, []).append(sy)
    out: list[dict] = []
    for lid, sy_list in grouped.items():
        out.append(
            {
                "line_id": lid,
                "measure_index": int(sy_list[0].get("measure_index", 0)),
                "slot_on": int(sy_list[0].get("slot_on", 0)),
                "start_s": float(sy_list[0].get("start_s", 0.0)),
                "end_s": float(sy_list[-1].get("end_s", 0.0)),
                "text": _join_syllable_texts(sy_list),
            }
        )
    return out


def _merge_syl_text(base: str, extra: str, syl: dict) -> str:
    lang = str(syl.get("lang") or "").lower()
    syllabic = str(syl.get("syllabic") or "single").lower()
    if lang in {"zh", "ja", "ko", "cjk"} or syllabic in {"middle", "end"}:
        return base + extra
    return f"{base} {extra}" if base and extra else (base or extra)


def inject_lyrics_into_musicxml(
    xml_bytes: bytes,
    lyrics_data: dict,
    view_kind: str,
    sync_map: dict | None = None,
    solo_source: str | None = None,
    vocal_bars: set[int] | None = None,
    lyric_anchor_slots: set[int] | None = None,
    lyric_coalesce_map: dict[int, int] | None = None,
) -> bytes:
    """Inject aligned lyrics or above-staff cue phrases into MusicXML bytes.

    Returns UTF-8 serialized MusicXML bytes without mutating base files on disk.
    """
    if view_kind not in VALID_VIEW_KINDS:
        raise ValueError(f"Unsupported view_kind {view_kind!r}; expected one of {sorted(VALID_VIEW_KINDS)}")
    if not lyrics_data:
        return xml_bytes

    root = ET.fromstring(xml_bytes)
    ns = _get_namespace(root)
    if ns:
        ET.register_namespace("", ns)

    _strip_existing_lyrics_and_cues(root)

    grid_source = str(lyrics_data.get("grid_source") or lyrics_data.get("mode") or "track_a_vad")
    use_lyric_tags = (
        grid_source == "track_b"
        and (
            view_kind in {"b_leadsheet", "b_piano"}
            or (view_kind == "variant_solo" and solo_source in {"track_b_vocal", "hybrid_fusion"})
        )
    )

    if use_lyric_tags:
        syllables = list(lyrics_data.get("syllables") or [])
        if view_kind == "b_leadsheet":
            target_part = 0
            slots = extract_xml_note_slots(root, target_part_idx=target_part, staff_filter=None)
            pairs = _match_syllables_direct(syllables, slots)
            for syl, slot in pairs:
                _attach_lyric(slot["element"], syl, ns)
        elif view_kind == "b_piano":
            target_part = _find_vocal_part_idx(root)
            slots = extract_xml_note_slots(root, target_part_idx=target_part, staff_filter=None)
            pairs = _match_syllables_direct(syllables, slots)
            for syl, slot in pairs:
                _attach_lyric(slot["element"], syl, ns)
        else:
            # variant_solo with solo_source in {"track_b_vocal", "hybrid_fusion"}
            target_part = 0
            slots = extract_xml_note_slots(root, target_part_idx=target_part, staff_filter="1")
            slots = [s for s in slots if s.get("voice") == "1"]
            if lyric_anchor_slots is not None:
                slots = [s for s in slots if int(s["slot_on"]) in lyric_anchor_slots]
            elif vocal_bars is not None:
                slots = [s for s in slots if int(s["measure_index"]) in vocal_bars]

            cmap = {int(k): int(v) for k, v in (lyric_coalesce_map or {}).items()}
            slot_by_on = {int(s["slot_on"]): s for s in slots if not s["is_tie_continuation"]}
            remapped_syls: list[dict] = []
            coalesce_extras: dict[int, list[dict]] = {}
            for syl in syllables:
                raw_on = syl.get("slot_on")
                if raw_on is not None and int(raw_on) in cmap:
                    target_on = cmap[int(raw_on)]
                    if target_on in slot_by_on:
                        coalesce_extras.setdefault(target_on, []).append(syl)
                        continue
                remapped_syls.append(syl)

            pairs = _match_syllables_dp(remapped_syls, slots)
            attached_by_on: dict[int, dict] = {}
            matched_ids: set[int] = set()
            for syl, slot in pairs:
                s_on = int(slot["slot_on"])
                matched_ids.add(id(syl))
                merged_syl = dict(syl)
                txt = str(merged_syl.get("text") or "")
                for ex in coalesce_extras.get(s_on, []):
                    txt = _merge_syl_text(txt, str(ex.get("text") or ""), ex)
                merged_syl["text"] = txt
                attached_by_on[s_on] = {"slot": slot, "syl": merged_syl}

            # Span-based overflow for unmatched syllables landing strictly inside a matched slot
            ordered_matched = [attached_by_on[k] for k in sorted(attached_by_on)]
            for syl in remapped_syls:
                if id(syl) in matched_ids or syl.get("slot_on") is None:
                    continue
                s_val = int(syl["slot_on"])
                m_idx = syl.get("measure_index")
                for item in ordered_matched:
                    sl = item["slot"]
                    if (m_idx is None or int(sl["measure_index"]) == int(m_idx)) and int(sl["slot_on"]) < s_val < int(sl["slot_off"]):
                        item["syl"]["text"] = _merge_syl_text(str(item["syl"].get("text") or ""), str(syl.get("text") or ""), syl)
                        break

            for item in ordered_matched:
                _attach_lyric(item["slot"]["element"], item["syl"], ns)
    else:
        _inject_cue_directions(root, lyrics_data, sync_map=sync_map, ns=ns)

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
