"""單曲管線编排域(§2–§10):輸入驗證、[A]→[G] 完整管線、proofread.md、
resume/输出就緒判断、--json-dir 收集。

自 stage2_arrange.py 純機械性拆分(行為零變動)。
arrangement.json/proofread.md 無時間戳 → 同輸入重跑 byte-identical(§12.9)。
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import replace
from pathlib import Path

from stage2_common import ArrangeError, NoteEvent
from stage2_grid import Grid, Slice, assign_slices, estimate_grid
from stage2_pattern import clip_to_measures, render_events
from stage2_score import (build_score, estimate_key, export_musescore_pdf,
                          parse_key_signature, roundtrip_midi,
                          roundtrip_musicxml)
from stage2_voicing import (LH_MAX_MIDI, LH_MIN_MIDI, check_violations,
                            dp_voicings, generate_candidates)

# 输入品質註記(§10.8;常量對照表,来源 README 階段 0 驗收記錄)
INPUT_QUALITY_NOTES = {
    "kevin_macleod-heartbreaking":
        "根音符合率 46%、OOD(README 階段 0 驗收記錄)——和弦輸入本身可疑,"
        "譜面忠实反映輸入;彈起來「不像」時先怀疑輸入而非 arranger。",
    "kevin_macleod-sneaky-snitch":
        "根音符合率 60%、OOD(README 階段 0 驗收記錄)——和弦輸入本身可疑,"
        "譜面忠实反映輸入;彈起來「不像」時先怀疑輸入而非 arranger。",
}


# ---------------------------------------------------------------------------
# 單曲管線编排(§2–§10)
# ---------------------------------------------------------------------------
def validate_input(data: dict, path: Path) -> None:
    """輸入驗證:A2 JSON 必要欄位 + recon 旗標(§2;不干净就停)。"""
    for key in ("chords", "beats", "downbeats", "smoothing"):
        if key not in data:
            raise ArrangeError(f"{path.name}:缺欄位 {key!r}")
    chords = data["chords"]
    if not isinstance(chords, list) or not chords:
        raise ArrangeError(f"{path.name}:chords 為空")
    prev_start: float | None = None
    for i, c in enumerate(chords):
        if not isinstance(c, dict) or not {"start", "end", "chord"} <= set(c):
            raise ArrangeError(f"{path.name}:chords[{i}] 缺欄位:{c!r}")
        s_val, e_val = float(c["start"]), float(c["end"])
        if not e_val > s_val:
            raise ArrangeError(f"{path.name}:chords[{i}] end<=start:{c!r}")
        if prev_start is not None and s_val < prev_start - 1e-9:
            raise ArrangeError(f"{path.name}:chords[{i}] 時間未遞增:{s_val} < {prev_start}")
        prev_start = s_val
    if len(data["beats"]) < 2:
        raise ArrangeError(f"{path.name}:beats 不足(<2)")
    if not data["downbeats"]:
        raise ArrangeError(f"{path.name}:downbeats 為空")
    sm = data["smoothing"]
    if not isinstance(sm, dict) or sm.get("btc_recon_ok") is not True:
        raise ArrangeError(
            f"{path.name}:smoothing.btc_recon_ok != true(輸入必须為 A2 全過産物)")


def sanitize_stage2_song_id(raw_stem: str) -> str:
    """Sanitize a filename stem so stage2 outputs can never escape out_dir."""
    import re
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(raw_stem or "").strip())
    s = re.sub(r"\.{2,}", "_", s)
    s = re.sub(r"[\s_]+", "_", s).strip("._- ")
    if not s:
        return "song"
    if len(s) > 80:
        digest = hashlib.sha1(str(raw_stem).encode("utf-8")).hexdigest()[:8]
        return f"{s[:71]}_{digest}"
    return s


def arrange_song(json_path: Path, out_dir: Path, pattern: str, n_policy: str,
                 key_override: str | None, no_pdf: bool) -> dict:
    """單曲完整管線 [A]→[G]。回傳摘要 dict(含 violations/roundtrip/pdf 状態)。"""
    song_id = sanitize_stage2_song_id(json_path.stem)
    data = json.loads(json_path.read_text(encoding="utf-8"))
    validate_input(data, json_path)
    chords: list[dict] = data["chords"]
    beats = [float(b) for b in data["beats"]]
    downbeats = [float(d) for d in data["downbeats"]]
    song_end_s = max(float(c["end"]) for c in chords)

    grid = estimate_grid(beats, downbeats, song_end_s)
    slices, cut_points, snap_events, unassigned = assign_slices(
        chords, beats, grid.measures)

    # -- hold 政策(§4):N/X 段延續前和弦 voicing 並標 inferred;無前和弦→rest --
    hold_logs: list[dict] = []
    if n_policy == "hold":
        prev: Slice | None = None
        for i, sl in enumerate(slices):
            if sl.parsed is None:
                if prev is not None:
                    slices[i] = replace(sl, parsed=prev.parsed, inferred=True)
                    hold_logs.append({"measure": sl.measure_index,
                                      "symbol": sl.symbol,
                                      "inherited_from": prev.symbol})
                else:
                    hold_logs.append({"measure": sl.measure_index,
                                      "symbol": sl.symbol,
                                      "note": "前面無和弦 → 仍為 rest"})
            else:
                prev = sl

    # -- [D] voicing:候選生成 + DP(真实和弦段;hold/inferred 段不進 DP,
    #    直接沿用前一個真实段的 voicing——§4「hold = 延續前一個和弦 voicing」)--
    real_idx = [i for i, sl in enumerate(slices)
                if sl.parsed is not None and not sl.inferred]
    cand_lists: list[list[tuple[int, ...]]] = []
    omitted: dict[int, list[int]] = {}
    for i in real_idx:
        cands, dropped = generate_candidates(slices[i].parsed)  # type: ignore[arg-type]
        cand_lists.append(cands)
        if dropped:
            omitted[i] = dropped
    chosen = dp_voicings(cand_lists)
    voicing_by_idx: dict[int, tuple[int, ...]] = {}
    for pos, i in enumerate(real_idx):
        voicing_by_idx[i] = chosen[pos]
    prev_real: tuple[int, ...] | None = None
    for i, sl in enumerate(slices):
        if sl.parsed is None:
            continue
        if sl.inferred:
            v = prev_real
            if v is None:
                raise ArrangeError(f"段 {i}(hold)前面沒有真实和弦——邏輯异常")
        else:
            v = voicing_by_idx[i]
            prev_real = v
        lh_pc = sl.parsed.bass_pc if sl.parsed.bass_pc is not None else sl.parsed.root_pc
        lh = (LH_MIN_MIDI + lh_pc,)
        if not (LH_MIN_MIDI <= lh[0] <= LH_MAX_MIDI):
            raise ArrangeError(f"{sl.parsed.symbol}:LH 根音超出 [{LH_MIN_MIDI},{LH_MAX_MIDI}]")
        slices[i] = replace(sl, voicing_rh=v, voicing_lh=lh,
                            omitted=tuple(omitted.get(i, ())))

    # -- [E] 節奏音型 + 裁剪到譜小節 --
    events, pat_logs = render_events(slices, grid, pattern)
    events = clip_to_measures(events, grid.ts)

    # -- [F] 調號 + Score + 匯出 --
    if key_override:
        tonic, mode = parse_key_signature(key_override)
        key_info = {"estimated": None, "overridden": True, "override_arg": key_override, "applied": f"{tonic}{mode}"}
    else:
        tonic, mode, minor_ratio = estimate_key(slices)
        key_info = {"estimated": {"tonic": tonic, "mode": mode,
                                  "minor_ratio": round(minor_ratio, 3)},
                    "overridden": False, "override_arg": None, "applied": f"{tonic}{mode}"}
    n_score_measures = math.ceil(len(beats) / grid.ts)
    score = build_score(events, n_score_measures, grid.ts, grid.bpm, tonic, mode)

    song_out = out_dir / song_id
    song_out.mkdir(parents=True, exist_ok=True)
    mid_path = song_out / f"{song_id}.mid"
    xml_path = song_out / f"{song_id}.musicxml"
    pdf_path = song_out / f"{song_id}.pdf"
    score.write("midi", fp=str(mid_path))
    score.write("musicxml", fp=str(xml_path))

    # -- [G] PDF --
    if no_pdf:
        pdf_info: dict = {"skipped": "--no-pdf"}
    else:
        pdf_info = export_musescore_pdf(xml_path, pdf_path)

    # -- 檢查 + round-trip(§12.7;獨立於写出路徑)--
    violations = check_violations(events)
    rt_midi = roundtrip_midi(mid_path, events, grid.bpm)
    rt_xml = roundtrip_musicxml(xml_path, events)

    # -- arrangement.json + proofread.md(§10;無時間戳 → 确定性)--
    unique_labels = sorted({c["chord"] for c in chords})
    fallbacks = [{"symbol": sl.symbol, "quality": sl.parsed.quality,
                  "used_intervals": list(sl.parsed.intervals)}
                 for sl in slices if sl.parsed is not None and sl.parsed.fallback]
    n_rest = sum(1 for sl in slices if sl.parsed is None)
    n_hold = sum(1 for sl in slices if sl.inferred)
    doc = {
        "song_id": song_id,
        "source_json": str(json_path),
        "pattern": pattern,
        "n_policy": n_policy,
        "input": {
            "audio": data.get("audio"),
            "n_chord_segments": len(chords),
            "smoothing": {k: data["smoothing"].get(k) for k in (
                "method", "p_stay", "n_segments_before", "n_segments_after",
                "snap", "snap_tolerance_s", "beats_used_for_snap",
                "btc_recon_ok")},
            "meta": {k: data.get("meta", {}).get(k) for k in (
                "smoothed_from", "btc_large_voca", "beat_this_checkpoint", "device")},
        },
        "grid": {"bpm": grid.bpm, "time_signature": f"{grid.ts}/4",
                 "n_measures_input": len(grid.measures),
                 "n_measures_score": n_score_measures, "n_beats": len(beats),
                 "per_measure_beats": list(grid.per_measure_beats),
                 "anomalies": list(grid.anomalies)},
        "key_signature": key_info,
        "counts": {"slices": len(slices), "notes": len(events),
                   "n_rest_slices": n_rest, "n_hold_slices": n_hold,
                   "n_cut_points": len(cut_points),
                   "n_unassigned_beats": unassigned},
        "slices": [{"measure": sl.measure_index, "symbol": sl.symbol,
                    "start_s": round(sl.start_s, 3), "end_s": round(sl.end_s, 3),
                    "beats": [sl.beat0, sl.beat1], "anchor": sl.anchor,
                    "snapped": sl.snapped, "inferred": sl.inferred,
                    "voicing_rh": list(sl.voicing_rh) if sl.voicing_rh else None,
                    "voicing_lh": list(sl.voicing_lh),
                    "omitted": list(sl.omitted)} for sl in slices],
        "notes": [{"s": e.staff, "o": e.onset, "d": e.dur, "p": e.midi}
                  for e in events],
        "cut_points": cut_points,
        "snap_events": snap_events,
        "pattern_logs": pat_logs,
        "hold_logs": hold_logs,
        "unique_labels": unique_labels,
        "fallbacks": fallbacks,
        "omissions": [{"measure_i": i, "dropped_semis": d} for i, d in sorted(omitted.items())],
        "violations": violations,
        "roundtrip": {"midi": rt_midi, "musicxml": rt_xml},
        "pdf": pdf_info,
        "lh_policy": "per-run:多和弦小節 LH 随和弦段移動(單和弦小節 = 拍1持续至小節尾,§7 特例)",
    }
    (song_out / "arrangement.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    (song_out / "proofread.md").write_text(
        render_proofread(doc, data, grid, slices, events, violations,
                         rt_midi, rt_xml, pdf_info, key_info, n_rest, n_hold,
                         hold_logs, fallbacks, cut_points, snap_events,
                         unassigned, pat_logs), encoding="utf-8")

    return {"song_id": song_id, "dir": song_out,
            "n_measures": n_score_measures, "n_slices": len(slices),
            "n_notes": len(events), "violations": violations,
            "roundtrip_ok": rt_midi["ok"] and rt_xml["ok"],
            "pdf": pdf_info, "rt_midi": rt_midi, "rt_xml": rt_xml}


def render_proofread(doc: dict, data: dict, grid: Grid, slices: list[Slice],
                     events: list[NoteEvent], violations: list[dict],
                     rt_midi: dict, rt_xml: dict, pdf_info: dict,
                     key_info: dict, n_rest: int, n_hold: int,
                     hold_logs: list[dict], fallbacks: list[dict],
                     cut_points: list[dict], snap_events: list[dict],
                     unassigned: int, pat_logs: list[dict]) -> str:
    """人工校訂清单(§10;全部數據驅動,不手動填;無時間戳)。"""
    sid = doc["song_id"]
    sm = doc["input"]["smoothing"]
    L: list[str] = []
    L.append(f"# proofread.md — {sid}(伴奏譜 v1,人工校訂清单)")
    L.append("")
    L.append("## 1. 輸入")
    L.append(f"- source JSON:`{doc['source_json']}`")
    L.append(f"- audio:`{doc['input']['audio']}`")
    L.append(f"- smoothed_from:`{doc['input']['meta'].get('smoothed_from')}`")
    L.append(f"- smoothing:{sm['n_segments_before']} 段 → {sm['n_segments_after']} 段"
             f"(snap={sm['snap']},tol={sm['snap_tolerance_s']}s,"
             f"吸附 {sm['beats_used_for_snap']} 邊界,btc_recon_ok={sm['btc_recon_ok']})")
    L.append("")
    L.append("## 2. 網格")
    L.append(f"- 估計 BPM:{grid.bpm}(beat=四分音符;median IBI)")
    L.append(f"- 拍號:{grid.ts}/4;輸入小節數 {len(grid.measures)}"
             f"(= len(downbeats));譜小節數 {doc['grid']['n_measures_score']}")
    L.append(f"- 異常清单:{len(grid.anomalies)} 項")
    for a in grid.anomalies:
        L.append(f"  - {a}")
    L.append(f"- 跨線切割點:{len(cut_points)} 個"
             + (":" + ", ".join(f"m{c['measure']}@{c['at_s']}s({c['symbol']})"
                                for c in cut_points[:8]) if cut_points else ""))
    L.append(f"- 無 beat 段吸附:{len(snap_events)} 個"
             + (":" + ", ".join(f"m{s['measure']}({s['symbol']})"
                                for s in snap_events[:8]) if snap_events else ""))
    L.append(f"- 無和弦覆盖的 beat:{unassigned}")
    L.append("")
    L.append("## 3. 詞彙")
    L.append(f"- unique 標籤數:{len(doc['unique_labels'])}(含 N/X)")
    if fallbacks:
        L.append(f"- **fallback 使用:{len(fallbacks)} 次**")
        for fb in fallbacks:
            L.append(f"  - {fb['symbol']}(quality={fb['quality']!r})→ "
                     f"用 {fb['used_intervals']} 替代")
    else:
        L.append("- fallback 使用:0 次(品質表全涵蓋)")
    L.append("")
    L.append("## 4. N/X 段")
    L.append(f"- rest 段數:{n_rest};hold(推測延续)段數:{n_hold}"
             f"(政策:`{doc['n_policy']}`)")
    for h in hold_logs:
        if "inherited_from" in h:
            L.append(f"  - m{h['measure']} {h['symbol']} → 延续 {h['inherited_from']}"
                     f"(**inferred**)")
        else:
            L.append(f"  - m{h['measure']} {h['symbol']}:(前面無和弦,仍為 rest)")
    L.append("")
    L.append("## 5. 約束檢查")
    L.append(f"- violations:**{len(violations)}**"
             + ("" if not violations else "(非 0 → 此曲验收失敗!)"))
    for v in violations:
        L.append(f"  - {v['kind']} @beat {v['onset_beat']}: {v['detail']}")
    L.append("")
    L.append("## 6. Round-trip")
    L.append(f"- MIDI(pretty_midi 重讀):{'PASS' if rt_midi['ok'] else 'FAIL'}"
             f"(want {rt_midi['n_want']} / got {rt_midi['n_got']}"
             + (f";diff {rt_midi['diff']}" if rt_midi['diff'] else "") + ")")
    L.append(f"- MusicXML(music21 重解析):{'PASS' if rt_xml['ok'] else 'FAIL'}"
             f"(want {rt_xml['n_want']} / got {rt_xml['n_got']}"
             + (f";diff {rt_xml['diff']}" if rt_xml['diff'] else "") + ")")
    L.append("")
    L.append("## 7. 調號")
    if key_info["overridden"]:
        L.append(f"- 手动覆盖(--key-signature):{key_info['applied']}")
    else:
        est = key_info["estimated"]
        L.append(f"- 估計:主音 {est['tonic']} {est['mode']}"
                 f"(minor 時長占比 {est['minor_ratio']:.0%});未被覆盖")
    L.append("- 拼法:沿用 BTC 升降名(v1 不做 key-aware enharmonic 重拼,§15)")
    L.append("")
    L.append("## 8. 輸入品質註記")
    note = INPUT_QUALITY_NOTES.get(sid)
    L.append(f"- {note}" if note else "- 無特殊註記(輸入品質無已知 OOD 記録)")
    L.append("")
    L.append("## 9. 目視检查建議")
    pdf_txt = ("已产出(見同目錄 .pdf)" if pdf_info.get("ok")
               else f"未产出/跳過:{pdf_info.get('error') or pdf_info.get('skipped')}")
    L.append(f"- PDF:{pdf_txt}")
    L.append("- 檢查頁數與首尾系統是否完整;特殊記號:跨線切割(重新觸發)、"
             "hold 段(inferred)、拍號異常小節(見 §2)")
    if pat_logs:
        L.append(f"- pattern 記帳({doc['pattern']}):{len(pat_logs)} 項"
                 + (":" + ", ".join(f"m{x['measure']}({x['kind']})"
                                    for x in pat_logs[:8]) if pat_logs else ""))
    L.append("")
    return "\n".join(L)


# ---------------------------------------------------------------------------
# resume / 输出就緒判断(§9;同 runner 慣例)
# ---------------------------------------------------------------------------
ARR_KEYS = ("song_id", "pattern", "n_policy", "grid", "notes", "violations",
            "roundtrip", "pdf", "slices", "counts")


def output_is_ready(
    path: Path,
    *,
    pattern: str | None = None,
    n_policy: str | None = None,
    key_override: str | None = None,
    no_pdf: bool | None = None,
    source_json: Path | None = None,
    check_key: bool = False,
) -> bool:
    """resume 判断:arrangement.json 與實體產物存在、過 schema、零違規、roundtrip/pdf 成功且參數相符。"""
    if not path.is_file():
        return False
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(doc, dict) or not all(k in doc for k in ARR_KEYS):
        return False
    if pattern is not None and doc.get("pattern") != pattern:
        return False
    if n_policy is not None and doc.get("n_policy") != n_policy:
        return False
    if not isinstance(doc.get("violations"), list) or len(doc["violations"]) > 0:
        return False
    rt = doc.get("roundtrip")
    if not isinstance(rt, dict):
        return False
    midi_rt = rt.get("midi")
    xml_rt = rt.get("musicxml")
    if not (isinstance(midi_rt, dict) and midi_rt.get("ok") is True):
        return False
    if not (isinstance(xml_rt, dict) and xml_rt.get("ok") is True):
        return False
    song_out = path.parent
    sid = doc.get("song_id")
    if not isinstance(sid, str) or not sid:
        return False
    for req_name in (f"{sid}.mid", f"{sid}.musicxml", "proofread.md"):
        if not (song_out / req_name).is_file():
            return False
    pdf = doc.get("pdf")
    if not isinstance(pdf, dict):
        return False
    if no_pdf is False:
        if pdf.get("ok") is not True or not (song_out / f"{sid}.pdf").is_file():
            return False
    else:
        if not (pdf.get("ok") is True or bool(pdf.get("skipped"))):
            return False
        if pdf.get("ok") is True and not (song_out / f"{sid}.pdf").is_file():
            return False
    ks = doc.get("key_signature") if isinstance(doc.get("key_signature"), dict) else {}
    if key_override is not None:
        if ks.get("overridden") is not True or ks.get("override_arg") != key_override:
            return False
    elif check_key:
        if ks.get("overridden"):
            return False
    if source_json is not None and source_json.is_file():
        if path.stat().st_mtime_ns < source_json.stat().st_mtime_ns:
            return False
    return True


def collect_json_files(json_dirs: list[Path], only: list[str] | None,
                       limit: int | None) -> list[Path]:
    """--json-dir(可重複)+ --only(stem 精確配對)+ --limit(§9)。"""
    found: dict[str, Path] = {}
    sanitized_seen: dict[str, Path] = {}
    for d in json_dirs:
        if not d.is_dir():
            raise ArrangeError(f"json 目錄不存在:{d}")
        for p in sorted(d.glob("*.json")):
            if p.stem in found:
                raise ArrangeError(f"song_id 重复:{p.stem}({found[p.stem]} 与 {p})")
            skey = sanitize_stage2_song_id(p.stem).lower()
            if skey in sanitized_seen:
                raise ArrangeError(f"sanitized song_id 衝突:{skey}({sanitized_seen[skey]} 与 {p})")
            sanitized_seen[skey] = p
            found[p.stem] = p
    if only:
        missing = [s for s in only if s not in found]
        if missing:
            raise ArrangeError(f"--only 指定但找不到:{missing}")
        picked = [found[s] for s in only]
    else:
        picked = [found[s] for s in sorted(found)]
    if limit is not None:
        if limit <= 0:
            raise ArrangeError(f"--limit 必須為正整數,實際 {limit}")
        picked = picked[:limit]
    return picked
