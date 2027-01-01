"""[R] 單曲管線编排域:輸入驗證 → [G][Q][K][S] → round-trip → violations →
melody.json / leadsheet.json / proofread.md(§2/§8.3/§12)。

确定性(§8.2/§14.8):melody.json/leadsheet.json/proofread.md/.mid 不寫時間戳 →
同輸入重跑 byte-identical;source_json/source_audio 記録 CLI 原樣路徑(沿 stage2
待辦 12① 慣例:正規化属未来小修)。
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from stage2_chords import _NAT_PC, parse_chord  # reuse(唯讀)
from stage2_score import parse_key_signature  # reuse(--key 解析;纯函数)
from stage3_common import (AUDIO_EXTS, BP_PARAM_SETS, LEADSHEET_REQUIRED_KEYS,
                           MELODY_REQUIRED_KEYS, SELECTION_PER_SONG,
                           SELECTION_POOLED, SELECTION_RULE, LeadSheetError,
                           RawNote)
from stage3_keyspelling import (build_chroma, diatonic_map, estimate_key,
                                mark_notes_source, respell_chord_root)
from stage3_quantize import (GRID_SOURCE, QuantGrid, QuantResult,
                             build_quant_grid, quantize_notes)
from stage3_score import (a2_kind, build_leadsheet_score,
                          export_mid_musicxml, export_musescore_pdf,
                          roundtrip_midi, roundtrip_musicxml)

# 輸入品質註記(§12.9;常量對照表,来源標注:stage1 記錄 / stage0 驗收記錄)
INPUT_QUALITY_NOTES = {
    "RWC_P041":
        "和弦排除率 66.2%(stage1 記錄)——譜面忠实反映輸入;「不像」時先怀疑輸入。",
    "adele-someone-like-you":
        "倍速锁歷史(136=67×2,stage0 記錄)——grid 如實沿用、不修 grid(§6);"
        "BPM 为估计值如实 reported,proofread §2 標註。",
}

AB_DIR_NAME = "stage3-v1-ab"   # §2 A/B 輸出慣例位置(proofread §8 条件渲染用)


# ---------------------------------------------------------------------------
# 輸入驗證(§2;沿 stage2 validate_input 慣例)
# ---------------------------------------------------------------------------
def validate_input(data: dict, path: Path) -> None:
    for key in ("chords", "beats", "downbeats", "smoothing"):
        if key not in data:
            raise LeadSheetError(f"{path.name}:缺欄位 {key!r}")
    chords = data["chords"]
    if not isinstance(chords, list) or not chords:
        raise LeadSheetError(f"{path.name}:chords 為空")
    for i, c in enumerate(chords):
        if not isinstance(c, dict) or not {"start", "end", "chord"} <= set(c):
            raise LeadSheetError(f"{path.name}:chords[{i}] 缺欄位:{c!r}")
        if not float(c["end"]) > float(c["start"]):
            raise LeadSheetError(f"{path.name}:chords[{i}] end<=start:{c!r}")
    if len(data["beats"]) < 2:
        raise LeadSheetError(f"{path.name}:beats 不足(<2)")
    if not data["downbeats"]:
        raise LeadSheetError(f"{path.name}:downbeats 為空")
    sm = data["smoothing"]
    if not isinstance(sm, dict) or sm.get("btc_recon_ok") is not True:
        raise LeadSheetError(
            f"{path.name}:smoothing.btc_recon_ok != true(輸入必须為 A2 全過産物)")


# ---------------------------------------------------------------------------
# 和弦放置(§8.1;錨點 beat → 16 分 slot;respell §7.2)
# ---------------------------------------------------------------------------
def place_chords(chord_segments: list[dict], beats: list[float], qg: QuantGrid,
                 tonic: str, mode: str
                 ) -> tuple[list, list[dict], list[dict], int, int]:
    """A2 和弦段 → ChordPlacement 列。回傳 (placements, respells, snap_events,
    n_rest 段數, n_fallback_kind 數)。

    符號放置於段錨點(段内首 beat;無 beat → 就近吸附、記帳)。
    跨小節線**不**重触發符號(持續和弦單符號;§6 切割語意属旋律 note)。
    """
    from stage3_common import ChordPlacement
    _dmap, in_key_names = diatonic_map(tonic, mode)
    placements: list = []
    respells: list[dict] = []
    snap_events: list[dict] = []
    n_rest = n_fallback = 0
    origin_beat = min(range(len(beats)), key=lambda j: abs(beats[j] - qg.t0)) if beats else 0
    seen_slots: dict[int, int] = {}
    for i, seg in enumerate(chord_segments):
        symbol = seg["chord"]
        parsed = parse_chord(symbol)
        if parsed is None:
            n_rest += 1
            continue
        s, e = float(seg["start"]), float(seg["end"])
        anchor = next((j for j, b in enumerate(beats) if s - 1e-9 <= b < e - 1e-9),
                      None)
        snapped = False
        if anchor is None:
            # Align with stage2 beat-index snap semantics (snap segment start to nearest beat)
            anchor = min(range(len(beats)), key=lambda j: abs(beats[j] - s))
            snapped = True
            snap_events.append({"seg": i, "symbol": symbol, "anchor_beat": anchor,
                                "reason": "段内無 beat → 依段首就近吸附(沿 stage2 §5 慣例)"})
        # Preserve stage2 beat-index grid semantics even on non-uniform beat arrays (H5)
        slot = (anchor - origin_beat) * 4
        if slot < 0:
            snap_events.append({"seg": i, "symbol": symbol, "anchor_beat": anchor,
                                "reason": "錨點早於網格 origin → clamp 至 slot 0"})
            slot = 0
        kind, fallback = a2_kind(symbol)
        if fallback:
            n_fallback += 1
        new_root, respelled = respell_chord_root(parsed.root_name, parsed.quality,
                                                 in_key_names)
        source, reason = "detected", None
        if respelled:
            source, reason = "inferred", "chord_respell"
            respells.append({"seg": i, "symbol": symbol,
                             "from": parsed.root_name, "to": new_root,
                             "key": f"{tonic} {mode}"})
        cp = ChordPlacement(symbol=symbol, root_name=new_root,
                            kind=kind, slot=slot, source=source,
                            reason=reason, anchor_beat=anchor,
                            anchor_snapped=snapped)
        # Deduplicate overlapping chord placements snapped to the same slot (H4)
        if slot in seen_slots:
            prev_idx = seen_slots[slot]
            snap_events.append({"seg": i, "symbol": symbol, "slot": slot,
                                "reason": f"同 slot={slot} 重疊和弦合併（覆寫先前 {placements[prev_idx].symbol}）"})
            placements[prev_idx] = cp
        else:
            seen_slots[slot] = len(placements)
            placements.append(cp)
    return placements, respells, snap_events, n_rest, n_fallback


# ---------------------------------------------------------------------------
# violations(§10①:任何約束違反 → 該曲驗收失敗;應為 0)
# ---------------------------------------------------------------------------
def check_violations(qres: QuantResult, qg: QuantGrid, n_measures: int,
                     placements: list) -> list[dict]:
    v: list[dict] = []
    spm = qg.slots_per_measure
    limit = n_measures * spm
    for i, q in enumerate(qres.notes):
        if q.dur_slots < 1:
            v.append({"kind": "short_note", "idx": i,
                      "detail": f"dur_slots={q.dur_slots} < 1"})
        if q.slot_on < 0 or q.slot_off > limit:
            v.append({"kind": "out_of_range", "idx": i,
                      "detail": f"span [{q.slot_on},{q.slot_off}) 超出 [0,{limit})"})
        if q.source not in ("detected", "inferred"):
            v.append({"kind": "bad_source", "idx": i, "detail": repr(q.source)})
        if q.spelling is None:
            v.append({"kind": "missing_spelling", "idx": i, "detail": "spelling=None"})
        else:
            st, al, oc = q.spelling
            if _NAT_PC[st] + al + 12 * (oc + 1) != q.midi:
                v.append({"kind": "spelling_mismatch", "idx": i,
                          "detail": f"{q.spelling} != midi {q.midi}"})
    # 單聲部:fragments 排序後相鄰不重疊
    frags = sorted(qres.fragments, key=lambda f: (f.slot_on, f.slot_off))
    for a, b in zip(frags, frags[1:]):
        if b.slot_on < a.slot_off:
            v.append({"kind": "voice_overlap", "idx": -1,
                      "detail": f"frag [{a.slot_on},{a.slot_off}) 与 [{b.slot_on},{b.slot_off}) 重疊"})
    # 切割時長守恆(§6)
    per_note: dict[int, int] = {}
    for f in qres.fragments:
        per_note[f.note_idx] = per_note.get(f.note_idx, 0) + f.dur_slots
    for i, q in enumerate(qres.notes):
        if per_note.get(i, 0) != q.dur_slots:
            v.append({"kind": "split_conservation", "idx": i,
                      "detail": f"fragment 總時值 {per_note.get(i, 0)} != {q.dur_slots}"})
    chord_slots_seen: set[int] = set()
    for cp in placements:
        if cp.slot < 0 or cp.slot >= limit:
            v.append({"kind": "chord_out_of_range", "idx": -1,
                      "detail": f"{cp.symbol} slot={cp.slot} 超出 [0,{limit})"})
        if cp.slot in chord_slots_seen:
            v.append({"kind": "chord_overlap", "idx": -1,
                      "detail": f"{cp.symbol} 與其他和弦重疊於 slot={cp.slot}"})
        chord_slots_seen.add(cp.slot)
    return v


def sanitize_stage3_song_id(raw_stem: str) -> str:
    """Sanitize a filename stem so stage3 outputs can never escape out_dir."""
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


# ---------------------------------------------------------------------------
# 核心管線(自 artifacts 起;self-test 合成路徑与真实路徑共用,[G]→[R])
# ---------------------------------------------------------------------------
def build_from_artifacts(json_path: Path, audio_path: Path, out_dir: Path,
                         raw_notes: list[RawNote], demucs_info: dict,
                         bp_set: str, postprocess_info: dict,
                         key_override: str | None, no_pdf: bool) -> dict:
    """[G]網格 → [Q]量化 → [K]key/拼譜 → [S]譜面/匯出 → [R]驗證/記帳。

    raw_notes = 已后處理(§5.3 過濾)的 BP note events(demucs/BP 不在此函數——
    §14.7 合成路徑直接呼叫此函數)。回傳摘要 dict。
    """
    song_id = json_path.stem
    data = json.loads(json_path.read_text(encoding="utf-8"))
    validate_input(data, json_path)
    chords: list[dict] = data["chords"]
    beats = [float(b) for b in data["beats"]]
    downbeats = [float(d) for d in data["downbeats"]]
    song_end_s = max(float(c["end"]) for c in chords)

    # -- [G][Q] 網格 + 量化 --------------------------------------------------------
    grid, qg = build_quant_grid(beats, downbeats, song_end_s)
    qres = quantize_notes(raw_notes, qg)

    # -- [K] key(K-S;覆盖時 estimate 仍記帳,§7.1)--------------------------------
    chroma = build_chroma(chords, raw_notes)
    key_est = estimate_key(chroma)
    if key_override:
        tonic, mode = parse_key_signature(key_override)
        key_info = {"estimated": key_est, "overridden": True,
                    "applied": f"{tonic} {mode}",
                    "override_arg": key_override}
    else:
        tonic, mode = key_est["tonic"], key_est["mode"]
        key_info = {"estimated": key_est, "overridden": False,
                    "applied": f"{tonic} {mode}"}

    # -- [K] 拼譜 + source 標記(§7.2/§7.3)----------------------------------------
    spelling_overrides = mark_notes_source(qres.notes, tonic, mode)

    # -- 和弦放置(respell 需 key;§7.2)---------------------------------------------
    placements, respells, chord_snap_events, n_rest, n_fallback = place_chords(
        chords, beats, qg, tonic, mode)

    # -- 譜小節數(覆盖 notes + chord 錨點)-----------------------------------------
    max_note_slot = max((q.slot_off for q in qres.notes), default=0)
    max_chord_slot = max((cp.slot for cp in placements), default=-1)
    n_slots_total = max(max_note_slot, max_chord_slot + 1, 1)
    n_measures = max(1, math.ceil(n_slots_total / qg.slots_per_measure))

    # -- [S] Score + 匯出(§8.2;陷阱①⑧:永远显式 fp)------------------------------
    score = build_leadsheet_score(qres.fragments, qres.notes, placements, qg,
                                  tonic, mode, n_measures)
    song_id = sanitize_stage3_song_id(json_path.stem)
    song_out = out_dir / song_id
    song_out.mkdir(parents=True, exist_ok=True)
    mid_path = song_out / f"{song_id}.leadsheet.mid"
    xml_path = song_out / f"{song_id}.leadsheet.musicxml"
    pdf_path = song_out / f"{song_id}.leadsheet.pdf"
    export_mid_musicxml(score, mid_path, xml_path)
    pdf_info: dict = ({"skipped": "--no-pdf"} if no_pdf
                      else export_musescore_pdf(xml_path, pdf_path))

    # -- [R] round-trip(§10①;比對基准 = 譜面片段)+ violations ---------------------
    rt_midi = roundtrip_midi(mid_path, qres.fragments, qres.notes, qg.slot_dur)
    rt_xml = roundtrip_musicxml(xml_path, qres.fragments, qres.notes)
    violations = check_violations(qres, qg, n_measures, placements)

    # -- source 統計(§7.3)---------------------------------------------------------
    n_det = sum(1 for q in qres.notes if q.source == "detected")
    n_inf = sum(1 for q in qres.notes if q.source == "inferred")
    cd = sum(1 for cp in placements if cp.source == "detected")
    ci = sum(1 for cp in placements if cp.source == "inferred")
    warnings = list(demucs_info.get("warnings", []))
    if key_est.get("uncertain"):
        warnings.append(
            f"key 不確定:K-S margin {key_est['margin']} < 0.05"
            f"(top1 {key_est['tonic']} {key_est['mode']} vs top2 {key_est['top2']})")

    # -- melody.json(§5.4;notes = 最終量化音符、網格時間;無時間戳)-----------------
    melody_doc = {
        "song_id": song_id,
        "source_audio": str(audio_path),
        "source_json": str(json_path),
        "demucs": {"model": demucs_info.get("model"),
                   "stem_rms_ratio": demucs_info.get("stem_rms_ratio"),
                   "warnings": demucs_info.get("warnings", [])},
        "bp_params": {"set": bp_set, **BP_PARAM_SETS[bp_set]},
        "postprocess": {"filter_rule": "adjacent<80ms & interval>12st",
                        **postprocess_info},
        "notes": [{"start_s": round(qg.slot_time(q.slot_on), 4),
                   "end_s": round(qg.slot_time(q.slot_off), 4),
                   "pitch_midi": q.midi,
                   "velocity": round(127 * q.amplitude),
                   "amplitude": round(q.amplitude, 4),
                   "confidence": round(q.confidence, 4),
                   "source": q.source, "reason": q.reason,
                   "quantized_dev_s": q.dev_s,
                   "slot": q.slot_on, "dur_slots": q.dur_slots}
                  for q in qres.notes],
        "selection_metrics": {
            "per_song": SELECTION_PER_SONG.get(song_id),
            "pooled": SELECTION_POOLED, "chosen": "P1", "rule": SELECTION_RULE,
            "source": "C:\\Temp\\opencode\\stage3-spike\\sel5\\selection-report.md"},
        "observed_metrics": {"set": bp_set, "post_filter": postprocess_info.get(
            "observed", {})},
        "velocity_note": "velocity = round(127×amplitude) derived(§5.4;BP 0.4.0 無獨立 velocity)",
        "confidence_note": "confidence = amplitude proxy(heuristic、非校準機率;§5.3)",
    }
    (song_out / "melody.json").write_text(
        json.dumps(melody_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # -- leadsheet.json(§8.3;決策記錄;無時間戳)------------------------------------
    n_frag_extra = len(qres.fragments) - len(qres.notes)
    ls_doc = {
        "song_id": song_id,
        "source_json": str(json_path),
        "source_audio": str(audio_path),
        "grid_source": GRID_SOURCE,
        "grid": {"bpm": grid.bpm, "time_signature": f"{grid.ts}/4",
                 "n_measures_input": len(grid.measures),
                 "n_measures_score": n_measures, "n_beats": len(beats),
                 "per_measure_beats": list(grid.per_measure_beats),
                 "anomalies": list(grid.anomalies),
                 "slot_dur_s": round(qg.slot_dur, 6),
                 "grid_origin_s": round(qg.t0, 4)},
        "quantize": {"subdivision": "16th", "stats": qres.stats,
                     "merges": qres.merges, "drops": qres.drops,
                     "truncations": qres.truncations,
                     "replacements": qres.replacements,
                     "pre_grid_drops": qres.pre_grid_drops,
                     "clamps": qres.clamps,
                     "split_points": qres.splits,
                     "over_tolerance": qres.over_tolerance,
                     "chord_anchor_snaps": chord_snap_events},
        "key": key_info,
        "spelling_overrides": spelling_overrides,
        "chord_respells": respells,
        "chords": {"n_segments": len(chords), "n_placements": len(placements),
                   "n_rest_segments": n_rest, "n_respelled": len(respells),
                   "n_fallback_kind": n_fallback,
                   "n_anchor_snapped": sum(1 for cp in placements if cp.anchor_snapped)},
        "source_counts": {"notes_detected": n_det, "notes_inferred": n_inf,
                          "chords_detected": cd, "chords_inferred": ci},
        "bp_params": {"set": bp_set, **BP_PARAM_SETS[bp_set]},
        "violations": violations,
        "roundtrip": {"midi": rt_midi, "musicxml": rt_xml,
                      "accounting": {
                          "n_melody_notes": len(qres.notes),
                          "n_score_fragments": len(qres.fragments),
                          "n_split_extras": n_frag_extra,
                          "equation_ok": (len(qres.fragments)
                                          == len(qres.notes) + n_frag_extra)}},
        "pdf": pdf_info,
        "warnings": warnings,
        "notes": [{"slot": f.slot_on, "dur_slots": f.dur_slots,
                   "midi": qres.notes[f.note_idx].midi, "note_idx": f.note_idx,
                   "spelling": list(qres.notes[f.note_idx].spelling or ()),
                   "source": qres.notes[f.note_idx].source,
                   "reason": qres.notes[f.note_idx].reason}
                  for f in qres.fragments],
    }
    (song_out / "leadsheet.json").write_text(
        json.dumps(ls_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # -- proofread.md(§12 九節;無時間戳)-------------------------------------------
    (song_out / "proofread.md").write_text(
        render_proofread(song_id, data, grid, qg, qres, n_measures, key_info,
                         spelling_overrides, respells, placements, n_rest,
                         n_fallback, chord_snap_events, demucs_info, bp_set,
                         postprocess_info, violations, rt_midi, rt_xml,
                         pdf_info, warnings, ls_doc, song_out),
        encoding="utf-8")

    return {"song_id": song_id, "dir": song_out,
            "n_notes": len(qres.notes), "n_fragments": len(qres.fragments),
            "n_measures": n_measures, "key": key_info["applied"],
            "key_margin": key_est["margin"], "violations": violations,
            "roundtrip_ok": bool(rt_midi["ok"] and rt_xml["ok"]),
            "rt_midi": rt_midi, "rt_xml": rt_xml, "pdf": pdf_info,
            "warnings": warnings, "grid_source": GRID_SOURCE}


# ---------------------------------------------------------------------------
# 真实路徑:[D] demucs → [E] BP → build_from_artifacts
# ---------------------------------------------------------------------------
def process_song(json_path: Path, audio_path: Path, out_dir: Path,
                 demucs_model: str, bp_set: str, key_override: str | None,
                 no_pdf: bool) -> dict:
    """單曲完整管線 [D]→[E]→[G]→[Q]→[K]→[S]→[R]。"""
    from stage3_melody import extract_raw_notes, observed_metrics, postprocess_filter
    from stage3_separate import separate_vocals

    # Validate A2 JSON BEFORE running expensive Demucs / Basic Pitch (M9)
    a2_data = json.loads(json_path.read_text(encoding="utf-8"))
    validate_input(a2_data, json_path)

    song_out = out_dir / sanitize_stage3_song_id(json_path.stem)
    demucs_info = separate_vocals(audio_path, song_out, model=demucs_model)
    raw_all = extract_raw_notes(Path(demucs_info["vocals_path"]), bp_set)
    n_before = len(raw_all)
    raw_notes, filtered = postprocess_filter(raw_all)
    postprocess_info = {"raw_notes": n_before, "filtered_notes": filtered,
                        "observed": observed_metrics(raw_notes)}
    return build_from_artifacts(json_path, audio_path, out_dir, raw_notes,
                                demucs_info, bp_set, postprocess_info,
                                key_override, no_pdf)


# ---------------------------------------------------------------------------
# proofread.md(§12 九節;全部數據驅動、不手動填;無時間戳)
# ---------------------------------------------------------------------------
def _fmt_spelling(sp) -> str:
    st, al = sp[0], sp[1]
    return f"{st}{'#' * al if al > 0 else 'b' * (-al)}"


def render_proofread(song_id: str, data: dict, grid, qg: QuantGrid,
                     qres: QuantResult, n_measures: int, key_info: dict,
                     spelling_overrides: list[dict], respells: list[dict],
                     placements: list, n_rest: int, n_fallback: int,
                     chord_snap_events: list[dict], demucs_info: dict,
                     bp_set: str, postprocess_info: dict, violations: list[dict],
                     rt_midi: dict, rt_xml: dict, pdf_info: dict,
                     warnings: list[str], ls_doc: dict, song_out: Path) -> str:
    sm = data.get("smoothing", {})
    est = key_info.get("estimated") or {}
    qstats = qres.stats.get("endpoint_deviations_slots", {})
    L: list[str] = []
    L.append(f"# proofread.md — {song_id}(lead sheet v1,人工校訂清单)")
    L.append("")
    L.append("## 1. 輸入")
    L.append(f"- source JSON:`{ls_doc['source_json']}`")
    L.append(f"- audio:`{ls_doc['source_audio']}`")
    L.append(f"- smoothing:{sm.get('n_segments_before')} 段 → "
             f"{sm.get('n_segments_after')} 段(snap={sm.get('snap')},"
             f"tol={sm.get('snap_tolerance_s')}s,"
             f"吸附 {sm.get('beats_used_for_snap')} 邊界,"
             f"btc_recon_ok={sm.get('btc_recon_ok')})")
    L.append("")
    L.append("## 2. 網格")
    L.append(f"- 估計 BPM:{grid.bpm}(beat=四分音符;median IBI)")
    L.append(f"- 拍號:{grid.ts}/4;輸入小節數 {len(grid.measures)}"
             f"(= len(downbeats));譜小節數 {n_measures}(uniform {grid.ts}/4)")
    L.append(f"- grid_source:`{GRID_SOURCE}`(§6 reuse stage2_grid)")
    L.append(f"- 量化網格:16 分(slot={ls_doc['grid']['slot_dur_s']}s,"
             f"origin={ls_doc['grid']['grid_origin_s']}s=首 downbeat)")
    L.append(f"- 異常清单:{len(grid.anomalies)} 項(继承 stage2 記帳;不修 grid)")
    for a in grid.anomalies:
        L.append(f"  - {a}")
    L.append("")
    L.append("## 3. 分離與抽取")
    L.append(f"- demucs 變體:{demucs_info.get('model')};"
             f"stem RMS ratio:{demucs_info.get('stem_rms_ratio')}")
    gate_txt = ("通過(人聲存在)" if (demucs_info.get('stem_rms_ratio') or 0) >= 0.01
                else f"**警告**:{'; '.join(demucs_info.get('warnings', [])) or 'RMS 過低'}")
    L.append(f"- no-vocal gate(閾值 0.01):{gate_txt}")
    obs = postprocess_info.get("observed", {})
    L.append(f"- BP 參數組:**{bp_set}**(§5.2 選定 P1;pooled 超範圍率 "
             f"P0={SELECTION_POOLED['P0']['rate']:.2%} vs "
             f"P1={SELECTION_POOLED['P1']['rate']:.2%})")
    L.append(f"- 本 run 觀測:notes {postprocess_info.get('raw_notes')} → "
             f"过滤後 {obs.get('n_notes', '?')}(超範圍 {obs.get('out_of_range', '?')},"
             f"率 {obs.get('out_of_range_rate', '?')})")
    L.append(f"- 后處理過濾(§5.3 adjacent<80ms & interval>12st):"
             f"剔除 {postprocess_info.get('filtered_notes', 0)} 支")
    L.append("")
    L.append("## 4. 量化(16 分網格)")
    L.append(f"- 端點偏差(slot 單位):mean={qstats.get('mean')},"
             f"p95={qstats.get('p95')},max={qstats.get('max')}"
             f"(n={qstats.get('n_endpoints')})")
    ot = qres.over_tolerance
    L.append(f"- 超容差(時值誤差 > 半格,§6 解讀見 stage3_quantize docstring):"
             f"{len(ot)} 筆")
    for x in ot[:12]:
        L.append(f"  - idx {x['idx']}(midi {x['midi']}):raw {x['raw_dur_slots']} → "
                 f"snapped {x['snapped_dur_slots']} slot(dev {x['dev_slots']})")
    if len(ot) > 12:
        L.append(f"  - …其余 {len(ot) - 12} 筆見 leadsheet.json quantize.over_tolerance")
    L.append(f"- 極短 note 合併:{len(qres.merges)} 筆;剔除:{len(qres.drops)} 筆")
    for x in qres.drops[:8]:
        L.append(f"  - 剔除 idx {x['idx']}(midi {x['midi']}):{x['reason']}")
    if len(qres.drops) > 8:
        L.append(f"  - …其余 {len(qres.drops) - 8} 筆見 leadsheet.json")
    L.append(f"- 跨小節線切割點:{len(qres.splits)} 個")
    for x in qres.splits[:8]:
        L.append(f"  - note idx {x['note_idx']} @slot {x['at_slot']}"
                 f"({x['at_s']}s,m{x['measure']})")
    if len(qres.splits) > 8:
        L.append(f"  - …其余 {len(qres.splits) - 8} 個見 leadsheet.json")
    if qres.truncations or qres.replacements or qres.pre_grid_drops or qres.clamps:
        L.append(f"- 單聲部守恆:截斷 {len(qres.truncations)}、同位取代/剔除 "
                 f"{len(qres.replacements)};網格前剔除 {len(qres.pre_grid_drops)}、"
                 f"clamp {len(qres.clamps)}(明細見 leadsheet.json quantize)")
    L.append("")
    L.append("## 5. key 與拼譜")
    if key_info["overridden"]:
        L.append(f"- 手动覆盖(--key):{key_info['applied']}"
                 f"(estimate 仍記帳:{est.get('tonic')} {est.get('mode')},"
                 f"margin {est.get('margin')})")
    else:
        L.append(f"- K-S 估計:{est.get('tonic')} {est.get('mode')}"
                 f"(margin {est.get('margin')};top2 {est.get('top2')})"
                 +(";**key 不確定**(margin < 0.05)" if est.get("uncertain") else ""))
    L.append(f"- 拼譜 override(全 inferred,§7.2):{len(spelling_overrides)} 筆")
    for x in spelling_overrides[:12]:
        L.append(f"  - idx {x['idx']}(midi {x['midi']},pc {x['pc']})→ "
                 f"{x['spelling']}(policy={x['policy']},key={x['key']})")
    if len(spelling_overrides) > 12:
        L.append(f"  - …其余 {len(spelling_overrides) - 12} 筆見 leadsheet.json")
    L.append(f"- 和弦 respell(全 inferred,§7.2):{len(respells)} 筆")
    for x in respells[:8]:
        L.append(f"  - {x['symbol']} → 根音 {x['from']} → {x['to']}(key={x['key']})")
    if len(respells) > 8:
        L.append(f"  - …其余 {len(respells) - 8} 筆見 leadsheet.json")
    L.append("")
    L.append("## 6. source 統計(§7.3)")
    sc = ls_doc["source_counts"]
    L.append(f"- notes:detected {sc['notes_detected']} / inferred {sc['notes_inferred']}")
    L.append(f"- chords:detected {sc['chords_detected']} / inferred {sc['chords_inferred']}"
             f"(rest 段 {n_rest};fallback kind {n_fallback};"
             f"錨點吸附 {ls_doc['chords']['n_anchor_snapped']})")
    L.append("")
    L.append("## 7. violations 與 round-trip")
    L.append(f"- violations:**{len(violations)}**"
             + ("" if not violations else "(非 0 → 此曲驗收失敗!)"))
    for x in violations[:10]:
        L.append(f"  - {x['kind']} @idx {x['idx']}:{x['detail']}")
    acct = ls_doc["roundtrip"]["accounting"]
    L.append(f"- round-trip(§10① 三方一致;基准=譜面片段 {acct['n_score_fragments']};"
             f"melody notes {acct['n_melody_notes']} + 切割-extra {acct['n_split_extras']},"
             f"守恆 {acct['equation_ok']}):")
    L.append(f"  - MIDI(pretty_midi 重讀):{'PASS' if rt_midi['ok'] else 'FAIL'}"
             f"(want {rt_midi['n_want']} / got {rt_midi['n_got']};"
             f"時值 {rt_midi['dur_total_want_s']}s vs {rt_midi['dur_total_got_s']}s"
             + (f";diff {rt_midi['diff']}" if rt_midi['diff'] else "") + ")")
    L.append(f"  - MusicXML(music21 重解析):{'PASS' if rt_xml['ok'] else 'FAIL'}"
             f"(want {rt_xml['n_want']} / got {rt_xml['n_got']};"
             f"時值 {rt_xml['dur_total_want_ql']} QL vs {rt_xml['dur_total_got_ql']} QL"
             + (f";diff {rt_xml['diff']}" if rt_xml['diff'] else "") + ")")
    L.append("")
    L.append("## 8. A/B 摘要(SheetSage2)")
    ab_metrics = song_out.parent.parent / AB_DIR_NAME / song_id / "ab-metrics.json"
    if ab_metrics.is_file():
        try:
            ab = json.loads(ab_metrics.read_text(encoding="utf-8"))
            m = ab.get("metrics", {})
            L.append(f"- ref=SheetSage2:VR {m.get('VR')} / VFA {m.get('VFA')} / "
                     f"RPA {m.get('RPA')} / RCA {m.get('RCA')} / OA {m.get('OA')}"
                     f"(口徑警告見 ab-report.md:一致性 ≠ 正確率)")
        except (OSError, json.JSONDecodeError):
            L.append("- ab-metrics.json 存在但無法解析(如實記帳)")
    else:
        L.append("- 未執行(SheetSage2 A/B 属另一批次;跑 stage3_ab.py 後重生成本節)")
    L.append("")
    L.append("## 9. 輸入品質註記與目視检查建議")
    note = INPUT_QUALITY_NOTES.get(song_id)
    L.append(f"- {note}" if note else "- 無特殊註記(輸入品質無已知 OOD 記録)")
    for w in warnings:
        L.append(f"- 警告:{w}")
    pdf_txt = (f"已产出({pdf_info.get('size')} B、{pdf_info.get('pages')} 頁)"
               if pdf_info.get("ok")
               else f"未产出/跳過:{pdf_info.get('error') or pdf_info.get('skipped')}")
    L.append(f"- PDF:{pdf_txt}")
    L.append("- 目視检查建議:頁數、chord symbol 是否渲染在譜表上方、"
             "跨線切割處、極短 note 合并/剔除處(§4)、key 不確定時先復核 §5")
    L.append("")
    return "\n".join(L)


# ---------------------------------------------------------------------------
# resume / 輸出就緒判断(§11;沿 stage2 output_is_ready 慣例)
# ---------------------------------------------------------------------------
def output_is_ready(
    song_out: Path,
    *,
    bp_set: str | None = None,
    key_override: str | None = None,
    no_pdf: bool = False,
) -> bool:
    """resume 判断:核心產物齐 + leadsheet.json/melody.json 過 schema、零違規、roundtrip/pdf 成功且參數相符。"""
    song_id = song_out.name
    required = ["melody.json", "leadsheet.json", "proofread.md", "vocals.wav",
                f"{song_id}.leadsheet.mid", f"{song_id}.leadsheet.musicxml"]
    for name in required:
        if not (song_out / name).is_file():
            return False
    try:
        ls = json.loads((song_out / "leadsheet.json").read_text(encoding="utf-8"))
        ml = json.loads((song_out / "melody.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not (isinstance(ls, dict) and isinstance(ml, dict)):
        return False
    if not all(k in ls for k in LEADSHEET_REQUIRED_KEYS):
        return False
    if not all(k in ml for k in MELODY_REQUIRED_KEYS):
        return False
    if not isinstance(ls.get("violations"), list) or len(ls["violations"]) > 0:
        return False
    rt = ls.get("roundtrip")
    if not isinstance(rt, dict):
        return False
    if not (isinstance(rt.get("midi"), dict) and rt["midi"].get("ok") is True):
        return False
    if not (isinstance(rt.get("musicxml"), dict) and rt["musicxml"].get("ok") is True):
        return False
    pdf = ls.get("pdf")
    if not isinstance(pdf, dict):
        return False
    if not no_pdf:
        if pdf.get("ok") is not True or not (song_out / f"{song_id}.leadsheet.pdf").is_file():
            return False
    else:
        if not (pdf.get("ok") is True or bool(pdf.get("skipped"))):
            return False
        if pdf.get("ok") is True and not (song_out / f"{song_id}.leadsheet.pdf").is_file():
            return False
    if bp_set is not None:
        bp_blk = ml.get("bp_params") if isinstance(ml.get("bp_params"), dict) else {}
        got_bp = bp_blk.get("set") or ml.get("bp_param_set")
        if got_bp != bp_set:
            return False
    key_blk = ls.get("key") if isinstance(ls.get("key"), dict) else {}
    if key_override is not None:
        if key_blk.get("override_arg") != key_override:
            return False
    else:
        if key_blk.get("override_arg") is not None or key_blk.get("overridden"):
            return False
    return True


# ---------------------------------------------------------------------------
# 輸入收集(§11;--audio-dir/--json-dir 可重複;PowerShell 不展開 glob → 自行比對)
# ---------------------------------------------------------------------------
def find_audio(audio_dir: Path, song_id: str) -> Path | None:
    for ext in AUDIO_EXTS:
        p = audio_dir / f"{song_id}{ext}"
        if p.is_file():
            return p
    return None


def collect_inputs(json_dirs: list[Path], audio_dirs: list[Path],
                   only: list[str] | None, limit: int | None
                   ) -> list[tuple[str, Path, Path]]:
    """配對:audio stem == json stem(沿 stage1 find_audio 慣例)。

    回傳 [(song_id, json_path, audio_path), ...];缺音檔 → LeadSheetError。
    """
    found: dict[str, Path] = {}
    sanitized_seen: dict[str, Path] = {}
    for d in json_dirs:
        if not d.is_dir():
            raise LeadSheetError(f"json 目錄不存在:{d}")
        for p in sorted(d.glob("*.json")):
            if p.stem in found:
                raise LeadSheetError(f"song_id 重复:{p.stem}({found[p.stem]} 与 {p})")
            skey = sanitize_stage3_song_id(p.stem).lower()
            if skey in sanitized_seen:
                raise LeadSheetError(f"sanitized song_id 衝突:{skey}({sanitized_seen[skey]} 与 {p})")
            sanitized_seen[skey] = p
            found[p.stem] = p
    if only:
        missing = [s for s in only if s not in found]
        if missing:
            raise LeadSheetError(f"--only 指定但找不到:{missing}")
        picked = [found[s] for s in only]
    else:
        picked = [found[s] for s in sorted(found)]
    if limit is not None:
        if limit <= 0:
            raise LeadSheetError(f"--limit 必須為正整數,實際 {limit}")
        picked = picked[:limit]
    out: list[tuple[str, Path, Path]] = []
    for jp in picked:
        ap = next((a for a in (find_audio(d, jp.stem) for d in audio_dirs) if a),
                  None)
        if ap is None:
            raise LeadSheetError(f"{jp.stem}:所有 --audio-dir 都找不到音檔"
                                 f"(副檔名 {AUDIO_EXTS})")
        out.append((jp.stem, jp, ap))
    return out