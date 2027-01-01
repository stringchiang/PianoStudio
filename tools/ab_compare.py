"""階段 1 A/B 對比工具:A0 baseline vs A1 HMM 平滑 vs A2 HMM+beat snapping。

(設計:Docs/design-stage1-smooth.md §11。本檔是對比結果的**可重現產生器**,
非一次性腳本;唯讀消費,不改動任何輸入。)

输入(全唯讀):
  - 三個 score-dir 的 summary.json + 逐曲計分 JSON
    (A0=results/rwc-scores、A1=results/rwc-smooth-scores、
     A2=results/rwc-smooth-snap-scores);
  - 100×2 平滑 JSON(results/rwc-smooth/、results/rwc-smooth-snap/)的
    `smoothing` 區塊 + `chords`(算後段數/flicker);
  - baseline JSON(results/rwc/)的 `chords`:flicker(before)自算
    (<0.6s 段數)＋ n_segments_before 交叉核對。

输出:results/rwc-ab/ab-compare.json(欄位見 --help 與檔尾 method 說明)。

閘門(all_pass=false → exit 1,输出仍写出供诊断):
  - 平滑 JSON 兩臂各 100 檔、全 btc_recon_ok=true、chords 非空;
  - A1/A2 summary n_scored=100、n_failed=0;
  - summary corpus_wcsr 與逐曲計分 JSON 复算一致(<1e-9);
  - smoothing.n_segments_before/after 與實際 chords 數一致。

用法:
  python tools\\ab_compare.py            # 預設路徑(上表)
  python tools\\ab_compare.py --out X    # 改输出路徑
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

# Windows 主控台 cp950 → 强制 UTF-8(與管线其他腳本同慣例)
sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

__version__ = "0.1.0"

REPO_ROOT = Path(__file__).resolve().parent.parent

VOCAB_ORDER = ("root", "majmin", "sevenths", "majmin_inv", "sevenths_inv")
ARMS = ("A0", "A1", "A2")
N_SONGS = 100
FLICKER_THRESHOLD_S = 0.6     # flicker 段定義:時長 < 0.6 s(設計 §11)
FLAT_TOL_PP = 0.5             # |Δ|<0.5pp 視同持平(回報慣例)
SPECIAL_SONGS = ("RWC_P031", "RWC_P025", "RWC_P041")
WCSR_XCHECK_TOL = 1e-9


# ---------------------------------------------------------------------------
# 读取(唯讀;坏檔/缺檔 → 回傳 None,由呼叫端计入問題清单)
# ---------------------------------------------------------------------------
def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def csr_map(row_or_none) -> dict:
    """{vocab: csr|None};缺詞彙/缺檔 → 全 None(不中斷对比)。"""
    if not isinstance(row_or_none, dict):
        return {v: None for v in VOCAB_ORDER}
    csr = row_or_none.get("csr") or {}
    return {v: csr.get(v) for v in VOCAB_ORDER}


def flicker_count(chords, thr: float = FLICKER_THRESHOLD_S) -> int:
    """flicker 段數:時長 (end−start) < thr 的 chord 段(§11 定义)。"""
    n = 0
    for c in chords or []:
        try:
            if float(c["end"]) - float(c["start"]) < thr:
                n += 1
        except (KeyError, TypeError, ValueError):
            continue
    return n


def wcsr_from_rows(rows: list) -> dict:
    """corpus WCSR = Σ(csr×gt_duration_s)/Σgt_duration_s(逐詞彙;csr=None 跳过)。

    與冻结 runner aggregate_wcsr 同公式(stage1_rwc.py)——用于交叉核對
    summary.json 的 corpus_wcsr。rows = 单曲計分 JSON 的 files 列。
    """
    num: dict = {v: 0.0 for v in VOCAB_ORDER}
    den: dict = {v: 0.0 for v in VOCAB_ORDER}
    for row in rows or []:
        v = row.get("vocabulary")
        if v not in num:
            continue
        csr, dur = row.get("csr"), row.get("gt_duration_s")
        if csr is None or dur is None:
            continue
        num[v] += csr * dur
        den[v] += dur
    return {v: (num[v] / den[v] if den[v] > 0 else None) for v in VOCAB_ORDER}


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="階段 1 A/B 對比(A0 baseline / A1 HMM / A2 HMM+snap),"
                    "輸出 results/rwc-ab/ab-compare.json")
    ap.add_argument("--a0-score-dir", type=Path,
                    default=REPO_ROOT / "results" / "rwc-scores")
    ap.add_argument("--a1-score-dir", type=Path,
                    default=REPO_ROOT / "results" / "rwc-smooth-scores")
    ap.add_argument("--a2-score-dir", type=Path,
                    default=REPO_ROOT / "results" / "rwc-smooth-snap-scores")
    ap.add_argument("--hmm-json-dir", type=Path,
                    default=REPO_ROOT / "results" / "rwc-smooth")
    ap.add_argument("--snap-json-dir", type=Path,
                    default=REPO_ROOT / "results" / "rwc-smooth-snap")
    ap.add_argument("--baseline-json-dir", type=Path,
                    default=REPO_ROOT / "results" / "rwc")
    ap.add_argument("--out", type=Path,
                    default=REPO_ROOT / "results" / "rwc-ab" / "ab-compare.json")
    args = ap.parse_args(argv)

    song_ids = [f"RWC_P{i:03d}" for i in range(1, N_SONGS + 1)]
    problems: list = []          # 閘門失敗原因(非空 → exit 1)

    # -- 三臂 summary + 逐曲計分 JSON --
    score_dirs = {"A0": args.a0_score_dir, "A1": args.a1_score_dir,
                  "A2": args.a2_score_dir}
    summaries: dict = {}
    per_song_csr: dict = {arm: {} for arm in ARMS}     # arm→{song:{vocab:csr}}
    wcsr_recomputed: dict = {}                          # arm→{vocab:float}
    for arm, sdir in score_dirs.items():
        summary = load_json(sdir / "summary.json")
        if summary is None:
            problems.append(f"{arm}:summary.json 缺損/不可解析({sdir})")
            summaries[arm] = None
            wcsr_recomputed[arm] = {v: None for v in VOCAB_ORDER}
            continue
        summaries[arm] = summary
        for ps in summary.get("per_song", []):
            per_song_csr[arm][ps.get("song_id")] = csr_map(ps)
        # 逐曲計分 JSON → WCSR 复算(交叉核對用)
        num = {v: 0.0 for v in VOCAB_ORDER}
        den = {v: 0.0 for v in VOCAB_ORDER}
        n_song_files = 0
        for sid in song_ids:
            doc = load_json(sdir / f"{sid}.json")
            if doc is None:
                # 三臂同等要求逐曲檔(WCSR 复算核對的完整性基础)
                problems.append(f"{arm}:缺逐曲計分 JSON {sdir / (sid + '.json')}")
                continue
            n_song_files += 1
            for row in doc.get("files", []):
                v = row.get("vocabulary")
                if v not in num:
                    continue
                csr, dur = row.get("csr"), row.get("gt_duration_s")
                if csr is None or dur is None:
                    continue
                num[v] += csr * dur
                den[v] += dur
        if n_song_files != N_SONGS:
            problems.append(f"{arm}:逐曲計分 JSON 僅 {n_song_files}/{N_SONGS} 檔")
        wcsr_recomputed[arm] = {v: (num[v] / den[v] if den[v] > 0 else None)
                                for v in VOCAB_ORDER}

    # -- corpus_wcsr 交叉核對(summary vs 逐曲复算)--
    xcheck_max_diff = 0.0
    xcheck_ok = True
    for arm in ARMS:
        summ = summaries[arm]
        if summ is None:
            continue
        for v in VOCAB_ORDER:
            a, b = (summ.get("corpus_wcsr") or {}).get(v), wcsr_recomputed[arm][v]
            if a is None or b is None:
                xcheck_ok = False
                problems.append(f"{arm}:corpus_wcsr[{v}] summary/复算 有一邊为 None")
                continue
            d = abs(a - b)
            xcheck_max_diff = max(xcheck_max_diff, d)
            if d > WCSR_XCHECK_TOL:
                xcheck_ok = False
                problems.append(f"{arm}:corpus_wcsr[{v}] summary={a!r} ≠ 复算={b!r}"
                                f"(diff {d:.2e})")

    # -- 平滑 JSON(兩臂):smoothing 區塊 + chords --
    smooth: dict = {"hmm": {}, "snap": {}}     # arm_key→{song_id: (smoothing, chords)}
    for arm_key, jdir in (("hmm", args.hmm_json_dir), ("snap", args.snap_json_dir)):
        for sid in song_ids:
            doc = load_json(jdir / f"{sid}.json")
            if doc is None:
                problems.append(f"平滑 {arm_key} 臂:缺/损 {jdir / (sid + '.json')}")
                continue
            sm = doc.get("smoothing")
            chords = doc.get("chords")
            if not isinstance(sm, dict):
                problems.append(f"平滑 {arm_key} 臂 {sid}:smoothing 區塊缺損")
                continue
            if sm.get("btc_recon_ok") is not True:
                problems.append(f"平滑 {arm_key} 臂 {sid}:btc_recon_ok≠true")
            if not isinstance(chords, list) or not chords:
                problems.append(f"平滑 {arm_key} 臂 {sid}:chords 为空")
                continue
            # 交叉核對:smoothing 記錄的段數 vs 實際 chords
            if sm.get("n_segments_after") != len(chords):
                problems.append(f"平滑 {arm_key} 臂 {sid}:n_segments_after="
                                f"{sm.get('n_segments_after')} ≠ len(chords)={len(chords)}")
            smooth[arm_key][sid] = (sm, chords)

    # -- baseline chords:flicker(before)＋ n_segments_before 核對 --
    base_chords: dict = {}
    for sid in song_ids:
        doc = load_json(args.baseline_json_dir / f"{sid}.json")
        chords = doc.get("chords") if isinstance(doc, dict) else None
        if not isinstance(chords, list) or not chords:
            problems.append(f"baseline:缺/坏 {args.baseline_json_dir / (sid + '.json')}")
            continue
        base_chords[sid] = chords
        for arm_key in ("hmm", "snap"):
            pair = smooth[arm_key].get(sid)
            if pair and pair[0].get("n_segments_before") != len(chords):
                problems.append(f"平滑 {arm_key} 臂 {sid}:n_segments_before="
                                f"{pair[0].get('n_segments_before')} ≠ baseline "
                                f"len(chords)={len(chords)}")

    # -- per_song_delta + 统计 --
    per_song_delta: list = []
    seg_counts = {"before": [], "after_hmm": [], "after_snap": []}
    flick_totals = {"before": 0, "after_hmm": 0, "after_snap": 0}
    for sid in song_ids:
        a0 = per_song_csr["A0"].get(sid, {v: None for v in VOCAB_ORDER})
        a1 = per_song_csr["A1"].get(sid, {v: None for v in VOCAB_ORDER})
        a2 = per_song_csr["A2"].get(sid, {v: None for v in VOCAB_ORDER})

        def _delta(x, y):
            return None if x is None or y is None else x - y

        hmm_pair = smooth["hmm"].get(sid)
        snap_pair = smooth["snap"].get(sid)
        bc = base_chords.get(sid)
        n_before = len(bc) if bc else (hmm_pair[0].get("n_segments_before")
                                       if hmm_pair else None)
        n_hmm = len(hmm_pair[1]) if hmm_pair else None
        n_snap = len(snap_pair[1]) if snap_pair else None
        f_before = flicker_count(bc) if bc else None
        f_hmm = flicker_count(hmm_pair[1]) if hmm_pair else None
        f_snap = flicker_count(snap_pair[1]) if snap_pair else None

        if n_before is not None:
            seg_counts["before"].append(n_before)
        if n_hmm is not None:
            seg_counts["after_hmm"].append(n_hmm)
        if n_snap is not None:
            seg_counts["after_snap"].append(n_snap)
        if f_before is not None:
            flick_totals["before"] += f_before
        if f_hmm is not None:
            flick_totals["after_hmm"] += f_hmm
        if f_snap is not None:
            flick_totals["after_snap"] += f_snap

        per_song_delta.append({
            "song_id": sid,
            "a0": a0, "a1": a1, "a2": a2,
            "delta_majmin": _delta(a1.get("majmin"), a0.get("majmin")),
            "delta_root": _delta(a1.get("root"), a0.get("root")),
            "delta_majmin_snap": _delta(a2.get("majmin"), a0.get("majmin")),
            "n_seg_before": n_before,
            "n_seg_after_hmm": n_hmm,
            "n_seg_after_snap": n_snap,
            "flicker_before": f_before,
            "flicker_after_hmm": f_hmm,
            "flicker_after_snap": f_snap,
        })

    # -- 逐曲 delta 分布(改善/恶化/持平;|Δ|<FLAT_TOL_PP pp 持平)--
    def _distribution(key: str) -> dict:
        vals = [(d["song_id"], d[key]) for d in per_song_delta
                if d[key] is not None]
        improved = [(s, x) for s, x in vals if x > FLAT_TOL_PP / 100.0]
        worsened = [(s, x) for s, x in vals if x < -FLAT_TOL_PP / 100.0]
        flat = [(s, x) for s, x in vals if abs(x) <= FLAT_TOL_PP / 100.0]
        mx = max(vals, key=lambda t: t[1]) if vals else None
        mn = min(vals, key=lambda t: t[1]) if vals else None
        return {
            "n_songs": len(vals),
            "improved": len(improved), "worsened": len(worsened),
            "flat": len(flat), "flat_abs_tol_pp": FLAT_TOL_PP,
            "max_improve": ({"song_id": mx[0], "delta_pp": round(mx[1] * 100, 3)}
                            if mx else None),
            "max_worsen": ({"song_id": mn[0], "delta_pp": round(mn[1] * 100, 3)}
                           if mn else None),
        }

    distribution = {"delta_majmin": _distribution("delta_majmin"),
                    "delta_root": _distribution("delta_root"),
                    "delta_majmin_snap": _distribution("delta_majmin_snap")}

    # -- 特写(P031/P025/P041)--
    special: dict = {}
    for sid in SPECIAL_SONGS:
        hmm_pair = smooth["hmm"].get(sid)
        snap_pair = smooth["snap"].get(sid)
        bc = base_chords.get(sid)
        sm = (hmm_pair or snap_pair or (None,))[0] or {}
        special[sid] = {
            "a0": per_song_csr["A0"].get(sid),
            "a1": per_song_csr["A1"].get(sid),
            "a2": per_song_csr["A2"].get(sid),
            "n_seg_before": len(bc) if bc else None,
            "n_seg_after_hmm": len(hmm_pair[1]) if hmm_pair else None,
            "n_seg_after_snap": len(snap_pair[1]) if snap_pair else None,
            "flicker_before": flicker_count(bc) if bc else None,
            "flicker_after_hmm": flicker_count(hmm_pair[1]) if hmm_pair else None,
            "flicker_after_snap": flicker_count(snap_pair[1]) if snap_pair else None,
            "smoothing": {k: sm.get(k) for k in
                          ("n_frames", "p_stay", "snap", "snap_tolerance_s",
                           "beats_used_for_snap", "btc_recon_ok")},
        }

    # -- 閘門汇总 --
    recon = {
        "hmm_ok": sum(1 for sm, _ in smooth["hmm"].values()
                      if sm.get("btc_recon_ok") is True),
        "snap_ok": sum(1 for sm, _ in smooth["snap"].values()
                       if sm.get("btc_recon_ok") is True),
        "n_total": N_SONGS,
    }
    scoring_gates = {}
    expected_ids = set(song_ids)
    for arm in ("A0", "A1", "A2"):
        s = summaries[arm]
        if s is None:
            scoring_gates[arm] = None
            continue
        got_ids = set((per_song_csr.get(arm) or {}).keys())
        n_per_song = len(got_ids)
        scoring_gates[arm] = {"n_scored": s.get("n_scored"),
                              "n_failed": s.get("n_failed"),
                              "n_per_song": n_per_song,
                              "failed": s.get("failed") or {}}
        if s.get("n_scored") != N_SONGS or s.get("n_failed") != 0:
            problems.append(f"{arm}:n_scored={s.get('n_scored')} "
                            f"n_failed={s.get('n_failed')}(閘門要求 {N_SONGS}/0)")
        if n_per_song != N_SONGS:
            problems.append(f"{arm}:per_song 僅有 {n_per_song} 首(閘門要求 {N_SONGS} 首)")
        if got_ids != expected_ids:
            missing = sorted(expected_ids - got_ids)
            extra = sorted(got_ids - expected_ids)
            problems.append(f"{arm}:per_song ID 不符 missing={missing} extra={extra}")

    all_pass = not problems

    # -- 输出 --
    out_doc = {
        "tool": "ab_compare", "version": __version__,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "inputs": {
            "a0_score_dir": str(args.a0_score_dir),
            "a1_score_dir": str(args.a1_score_dir),
            "a2_score_dir": str(args.a2_score_dir),
            "hmm_json_dir": str(args.hmm_json_dir),
            "snap_json_dir": str(args.snap_json_dir),
            "baseline_json_dir": str(args.baseline_json_dir),
        },
        "method": {
            "corpus_wcsr": ("corpus WCSR(vocab v) = Σ_i(csr_{i,v} × dur_i) / "
                            "Σ_i dur_i,dur_i = 逐曲計分 JSON 列的 gt_duration_s"
                            "(csr=None 跳过;與冻结 runner aggregate_wcsr 同公式)。"
                            "本檔 corpus_wcsr 直接取各 score-dir summary.json"
                            "(runner 已算),并以逐曲 JSON 复算交叉核對"
                            f"(tol={WCSR_XCHECK_TOL:g})。"),
            "delta": ("delta_majmin/delta_root = A1−A0 逐曲逐詞彙 raw CSR 差"
                      "(×100 = percentage points);delta_majmin_snap = A2−A0。"
                      f"分布统计以 |Δ|≤{FLAT_TOL_PP}pp 視同持平。"),
            "flicker": (f"flicker 段 = 時長 (end−start) < {FLICKER_THRESHOLD_S}s 的"
                        "和弦段;before 自 baseline JSON chords 自算(平滑 JSON 無"
                        "此欄位),after_hmm/after_snap 自各臂平滑 JSON chords 自算。"),
            "segment_stats": ("段數 = len(chords);mean/median 為 100 曲的"
                              "算術平均/中位數(before 三臂共用 baseline)。"),
        },
        "gates": {
            "all_pass": all_pass,
            "smoothing_json_count": {"hmm": len(smooth["hmm"]),
                                     "snap": len(smooth["snap"]),
                                     "expected": N_SONGS},
            "recon": recon,
            "scoring": scoring_gates,
            "corpus_wcsr_xcheck": {"ok": xcheck_ok,
                                   "max_abs_diff": xcheck_max_diff},
            "problems": problems,
        },
        "corpus_wcsr": {arm: (summaries[arm] or {}).get("corpus_wcsr")
                        for arm in ARMS},
        "corpus_wcsr_recomputed": wcsr_recomputed,
        "segment_stats": {k: {"n": len(v),
                              "mean": round(statistics.fmean(v), 2) if v else None,
                              "median": statistics.median(v) if v else None}
                          for k, v in seg_counts.items()},
        "flicker_stats": {
            "threshold_s": FLICKER_THRESHOLD_S,
            "total_segments": flick_totals,
            # 各臂 flicker 段佔該臂全部段的比例(分母 = 該臂段數總和,非曲數;
            # before 對 baseline、after_hmm/after_snap 對各臂平滑後 chords)
            "pct_of_all_segments": {
                k: (round(flick_totals[k] / sum(seg_counts[key]) * 100, 2)
                    if seg_counts.get(key) else None)
                for k, key in (("before", "before"),
                               ("after_hmm", "after_hmm"),
                               ("after_snap", "after_snap"))},
        },
        "delta_distribution": distribution,
        "per_song_delta": per_song_delta,
        "special_cases": special,
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out_doc, ensure_ascii=False, indent=2),
                        encoding="utf-8")

    # -- stdout 摘要 --
    print(f"corpus WCSR(%,曲長加權):")
    header = f"{'arm':<4}" + "".join(f"{v:>14}" for v in VOCAB_ORDER)
    print(header)
    for arm in ARMS:
        cw = out_doc["corpus_wcsr"][arm] or {}
        row = f"{arm:<4}" + "".join(
            f"{(cw.get(v) * 100 if cw.get(v) is not None else float('nan')):>13.2f} "
            for v in VOCAB_ORDER)
        print(row)
    print(f"\n段數 mean/median:before={out_doc['segment_stats']['before']} "
          f"hmm={out_doc['segment_stats']['after_hmm']} "
          f"snap={out_doc['segment_stats']['after_snap']}")
    print(f"flicker(<{FLICKER_THRESHOLD_S}s)總段數:{flick_totals}")
    print(f"recon:hmm {recon['hmm_ok']}/{recon['n_total']}, "
          f"snap {recon['snap_ok']}/{recon['n_total']}")
    print(f"WCSR 交叉核對:max_abs_diff={xcheck_max_diff:.2e} ok={xcheck_ok}")
    for key in ("delta_majmin", "delta_root", "delta_majmin_snap"):
        d = distribution[key]
        print(f"{key}:改善 {d['improved']} / 恶化 {d['worsened']} / "
              f"持平 {d['flat']}(tol ±{FLAT_TOL_PP}pp);"
              f"最大改善 {d['max_improve']},最大恶化 {d['max_worsen']}")
    for sid, sc in special.items():
        print(f"特写 {sid}:段 {sc['n_seg_before']}→hmm {sc['n_seg_after_hmm']}"
              f"→snap {sc['n_seg_after_snap']} | flicker {sc['flicker_before']}"
              f"→{sc['flicker_after_hmm']}→{sc['flicker_after_snap']}"
              f" | majmin a0/a1/a2={sc['a0']['majmin'] if sc['a0'] else None}/"
              f"{sc['a1']['majmin'] if sc['a1'] else None}/"
              f"{sc['a2']['majmin'] if sc['a2'] else None}")
    print(f"\n閘門:{'全部通過' if all_pass else f'{len(problems)} 個問題'}")
    for p in problems[:20]:
        print(f"  - {p}")
    if len(problems) > 20:
        print(f"  ...(共 {len(problems)} 個,详见输出 JSON gates.problems)")
    print(f"\n输出 → {args.out}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
