"""[AB] SheetSage2 A/B 对比域(主 venv;§9/§10③)。

職責(§11):subprocess 呼叫 `.venv-sheetsage2` 跑 infer.py → 收錄輸出 →
mir_eval 五指標對比 → ab-report.md。§16 步驟 2 實作 + 合成 self-test
(§14.9);**步驟 6 實跑(2026-12-25)**。

實跑批小修(2026-12-25;接口不变、selftest 無感):
- **路徑 bug 修復**:`--output`/音檔路徑 resolve 為絕對再傳 subprocess——原實作
  直接把相對路徑丟給 cwd=快照目錄的 infer.py,輸出全落進快照目錄內(實跑 0/5 誘因)。
- run_ss2_infer:exit≠0 亦判失敗(原僅看 mid 存在與否);stderr 保留 2000 字元
  (「錯誤原文如實記帳」);回傳墙鐘秒數供報告用時記帳。
- write_ab_report:表格補「兩方向五指標」(任務書步驟 3;原表僅 reverse OA)、
  用時記帳表、key 交叉訊号附錄(任務書步驟 4;明標非正式)、口徑警告節補
  reference 任意性 + NC 不重新散布声明;新增可選 failures 參數(失敗曲如實入報告)。

跨 venv 接口=檔案(§9.1):
- runner:`D:\\Code\\PianoSheet\\.venv-sheetsage2\\Scripts\\python.exe infer.py <audio>
  --output <dir>`;cwd = 快照目錄 `Datasets\\sheetsage2\\SheetSage2`。
- env 必設 `PYTHONUTF8=1` + `PYTHONIOENCODING=utf-8`——cp950 主控台會因
  deprecation warning emoji 崩(ss2-smoke-report §3b 実據)。
- 对比:`mir_eval.melody.evaluate(ref_time, ref_freq, est_time, est_freq)`
  (0.8.2 実測;回傳 keys 'Voicing Recall'/'Voicing False Alarm'/'Raw Pitch
  Accuracy'/'Raw Chroma Accuracy'/'Overall Accuracy' → VR/VFA/RPA/RCA/OA)。
- **無聲區段必须填非正頻率**(mir_eval docstring 警告:缺值会被線性內插污染)。
- 口徑警告(写進 ab-report.md):這是「與 SheetSage2 的一致性」、**不是正確率**——
  兩邊都不是 GT;SheetSage2 自身限制(16 分網格、無延伸和弦、僅 pop/steady beat)
  如實標註。方向:ref=SheetSage2 為主口徑、反方向也算(§9.2)。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from stage3_common import REPO_ROOT, LeadSheetError

SS2_VENV_PYTHON = REPO_ROOT / ".venv-sheetsage2" / "Scripts" / "python.exe"
SS2_SNAPSHOT_DIR = REPO_ROOT / "Datasets" / "sheetsage2" / "SheetSage2"
SS2_TIMEOUT_S = 3600          # 無官方速度數字;spike 実測 168s 曲墙鐘 125.9s → 宽松上限
HOP_S = 0.01                  # frame 粒度 10ms(两側同一時間軸)
EVENT_WINDOW_S = 0.15         # §9.2 事件重疊:onset ±150ms 且同 pc

CALIBER_WARNING = (
    "口徑警告:本報告是「與 SheetSage2 的一致性」、**不是正確率**——兩邊都不是 GT;"
    "SheetSage2 自身限制(16 分網格、無延伸和弦、僅 pop/steady beat)如實標註。"
    "定位:相對一致性訊号(補「無 GT」缺口的一層),不当品質背書(§9.2/§10③)。")

METRIC_KEYS = {"VR": "Voicing Recall", "VFA": "Voicing False Alarm",
               "RPA": "Raw Pitch Accuracy", "RCA": "Raw Chroma Accuracy",
               "OA": "Overall Accuracy"}


# ---------------------------------------------------------------------------
# SheetSage2 推理(独立 venv、subprocess)
# ---------------------------------------------------------------------------
def run_ss2_infer(audio_path: Path, out_dir: Path) -> dict:
    """跑 SheetSage2 infer.py(独立 venv)→ out_dir;回傳状態 dict。"""
    if not SS2_VENV_PYTHON.is_file():
        raise LeadSheetError(f"SheetSage2 venv 不存在:{SS2_VENV_PYTHON}")
    if not (SS2_SNAPSHOT_DIR / "infer.py").is_file():
        raise LeadSheetError(f"SheetSage2 快照缺失:{SS2_SNAPSHOT_DIR / 'infer.py'}")
    if not audio_path.is_file():
        raise LeadSheetError(f"音檔不存在:{audio_path}")
    out_dir.mkdir(parents=True, exist_ok=True)
    # 路徑必須轉絕對:subprocess cwd=快照目錄,相對路徑會被 infer.py
    # 解析到快照目錄下(2026-12-25 實跑 bug:--out-dir Relative 時全部輸出
    # 落進 Datasets\sheetsage2\SheetSage2\results\...)。
    audio_abs = audio_path.resolve()
    out_abs = out_dir.resolve()
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    t0 = time.perf_counter()
    r = subprocess.run(
        [str(SS2_VENV_PYTHON), "infer.py", str(audio_abs), "--output", str(out_abs)],
        cwd=str(SS2_SNAPSHOT_DIR), env=env, capture_output=True, text=True,
        timeout=SS2_TIMEOUT_S)
    elapsed = round(time.perf_counter() - t0, 1)
    mid = out_abs / "melody_vocal.mid"
    return {"exit": r.returncode, "out_dir": str(out_abs),
            "melody_vocal_mid": mid.is_file(), "elapsed_s": elapsed,
            "stderr_tail": (r.stderr or "").strip()[-2000:]}


# ---------------------------------------------------------------------------
# (time, freq) 序列構造(兩側同一時間軸;無聲填非正頻率)
# ---------------------------------------------------------------------------
def _midi_to_hz(midi: int) -> float:
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def notes_to_frames(notes: list[dict], times) -> list[float]:
    """note 列({start_s,end_s,pitch_midi})→ frame freq 列(無聲 = -1.0)。

    重疊時:时间排序後較晚者覆盖(确定性)。
    """
    freqs = [-1.0] * len(times)
    for nt in sorted(notes, key=lambda x: (float(x["start_s"]), float(x["end_s"]))):
        s, e = float(nt["start_s"]), float(nt["end_s"])
        f = _midi_to_hz(int(nt["pitch_midi"]))
        i0 = max(0, int(s / HOP_S))
        i1 = min(len(times) - 1, int((e - 1e-9) / HOP_S))
        for i in range(i0, i1 + 1):
            if times[i] < e - 1e-9 and times[i] >= s - 1e-9:
                freqs[i] = f
    return freqs


def midi_to_frames(mid_path: Path, times) -> list[float]:
    """SheetSage2 melody_vocal.mid(pretty_midi 唯讀)→ frame freq 列。"""
    import pretty_midi
    pm = pretty_midi.PrettyMIDI(str(mid_path))
    notes = [{"start_s": nt.start, "end_s": nt.end, "pitch_midi": nt.pitch}
             for inst in pm.instruments for nt in inst.notes]
    return notes_to_frames(notes, times)


def build_times(duration_s: float) -> list[float]:
    n = max(2, int(duration_s / HOP_S) + 2)
    return [i * HOP_S for i in range(n)]


# ---------------------------------------------------------------------------
# 对比(§9.2)
# ---------------------------------------------------------------------------
def event_overlap(ref_notes: list[dict], est_notes: list[dict]) -> dict:
    """事件級重疊:1-對-1 匹配(每個 est onset 至多配對 1 個 ref onset, ±150ms 同 pc)。"""
    def onsets(notes):
        return sorted((float(x["start_s"]), int(x["pitch_midi"]) % 12) for x in notes)
    ro, eo = onsets(ref_notes), onsets(est_notes)
    used_est: set[int] = set()
    matched = 0
    for rt, rpc in ro:
        best_j = None
        best_dt = float("inf")
        for j, (et, epc) in enumerate(eo):
            if j in used_est or rpc != epc:
                continue
            dt = abs(rt - et)
            if dt <= EVENT_WINDOW_S and dt < best_dt:
                best_dt = dt
                best_j = j
        if best_j is not None:
            used_est.add(best_j)
            matched += 1
    return {"n_ref_onsets": len(ro), "n_matched": matched,
            "ratio": round(matched / len(ro), 4) if ro else None}


def compare_sides(ref_notes: list[dict], est_notes: list[dict]) -> dict:
    """两側 note 列 → mir_eval 五指標(同一時間軸、無聲填 -1)。"""
    if not ref_notes and not est_notes:
        empty_metrics = {short: None for short in METRIC_KEYS}
        empty_metrics["event_overlap_ref_to_est"] = event_overlap(ref_notes, est_notes)
        return {"metrics": empty_metrics, "empty": True,
                "n_ref_notes": 0, "n_est_notes": 0, "duration_s": 0.0}
    import mir_eval
    import numpy as np
    dur = max([float(x["end_s"]) for x in ref_notes + est_notes] or [1.0])
    times = build_times(dur)
    ref_f = notes_to_frames(ref_notes, times)
    est_f = notes_to_frames(est_notes, times)
    t_arr = np.asarray(times, dtype=float)
    scores = mir_eval.melody.evaluate(t_arr, np.asarray(ref_f, dtype=float),
                                      t_arr, np.asarray(est_f, dtype=float))
    metrics = {short: round(float(scores[full]), 4)
               for short, full in METRIC_KEYS.items()}
    metrics.update({"event_overlap_ref_to_est": event_overlap(ref_notes, est_notes)})
    return {"metrics": metrics,
            "n_ref_notes": len(ref_notes), "n_est_notes": len(est_notes),
            "duration_s": round(dur, 3)}


def compare_song(core_song_dir: Path, ss2_mid: Path) -> dict:
    """單曲对比:ref=SheetSage2(主口徑)+ 反方向(§9.2)。"""
    melody = json.loads((core_song_dir / "melody.json").read_text(encoding="utf-8"))
    ours = melody["notes"]
    import pretty_midi
    pm = pretty_midi.PrettyMIDI(str(ss2_mid))
    ss2_notes = [{"start_s": nt.start, "end_s": nt.end, "pitch_midi": nt.pitch}
                 for inst in pm.instruments for nt in inst.notes]
    primary = compare_sides(ss2_notes, ours)          # ref=SheetSage2(主口徑)
    reverse = compare_sides(ours, ss2_notes)          # ref=ours(方向性記帳)
    return {"song_id": core_song_dir.name, "primary": primary, "reverse": reverse,
            "caliber_warning": CALIBER_WARNING}


# ---------------------------------------------------------------------------
# Key 交叉訊号(非正式;ab-report 附錄;任務書步驟 4)
# ---------------------------------------------------------------------------
def _norm_key(raw: str) -> tuple[str, str]:
    """key 字串正規化 → (tonic, mode)。"E:major"/"E major"→("E","major");
    ABC 大寫裸調名(K:E)預設 major。比對用,不改寫原值。"""
    s = (raw or "").strip()
    for sep in (":", " "):
        if sep in s:
            tonic, mode = s.split(sep, 1)
            mode = mode.strip().lower()
            mode = ("major" if mode.startswith("maj")
                    else "minor" if mode.startswith("min") else mode)
            return tonic.strip(), mode
    return s, "major"


def get_ss2_key(ss2_dir: Path) -> str | None:
    """SheetSage2 key:優先 events.json 首個非空 values.key(如 "E:major");
    fallback score.abc 的 K: header(如 "K:E")。"""
    ev = ss2_dir / "events.json"
    if ev.is_file():
        try:
            data = json.loads(ev.read_text(encoding="utf-8"))
            for e in data.get("events", []):
                k = (e.get("values") or {}).get("key")
                if k:
                    return str(k)
        except (json.JSONDecodeError, OSError, AttributeError):
            pass
    abc = ss2_dir / "score.abc"
    if abc.is_file():
        for line in abc.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("K:"):
                return line[2:].strip()
    return None


def get_our_key(core_song_dir: Path) -> dict | None:
    """我們 K-S key:leadsheet.json key 區塊(applied/estimated)。"""
    ls_path = core_song_dir / "leadsheet.json"
    if not ls_path.is_file():
        return None
    try:
        ls = json.loads(ls_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    k = ls.get("key") or {}
    est = k.get("estimated") or {}
    if not k.get("applied"):
        return None
    return {"applied": str(k["applied"]), "margin": est.get("margin"),
            "top2": est.get("top2"), "overridden": bool(k.get("overridden"))}


def get_key_crosscheck(core_song_dir: Path, ss2_dir: Path) -> dict:
    """逐曲 key 交叉訊号列(非正式;明標不进驗收)。"""
    ss2_raw = get_ss2_key(ss2_dir)
    ours = get_our_key(core_song_dir)
    match = None
    if ss2_raw and ours:
        match = (_norm_key(ss2_raw) == _norm_key(ours["applied"]))
    return {"ss2_key_raw": ss2_raw, "ours": ours, "match": match}


# ---------------------------------------------------------------------------
# 報告(§10③;ab-report.md;無時間戳 → 确定性;用時為實跑量測值)
# ---------------------------------------------------------------------------
def _ev_txt(m: dict) -> str:
    ev = m.get("event_overlap_ref_to_est")
    if ev and ev.get("ratio") is not None:
        return f"{ev['n_matched']}/{ev['n_ref_onsets']} = {ev['ratio']:.1%}"
    return "n/a"


def write_ab_report(rows: list[dict], out_path: Path,
                    failures: dict[str, str] | None = None) -> None:
    """逐曲表(兩方向五指標)+ 均值 + 口徑警告節 + 用時記帳 + key 交叉訊號
    附錄(§9.2/§10③;任務書步驟 3/4)。rows = compare_song 结果列。"""
    L: list[str] = []
    L.append("# ab-report.md — SheetSage2 A/B(旋律;5 首)")
    L.append("")
    L.append("## 口徑警告節")
    L.append("")
    L.append(f"- {CALIBER_WARNING}")
    L.append("- **reference 選擇的任意性**:以 SheetSage2 當 ref 是任意選擇"
             "(先驗:它輸出記譜規範、我們的輸出带量化;§9.2)——故兩方向都算,"
             "以 ref=SheetSage2 為主口徑;數字解讀須两方向並看。")
    L.append("- **SheetSage2 自身限制**(survey L187):16 分網格、無延伸和弦、"
             "僅 pop/steady beat——RWC/Adele/Rihanna 皆在其訓練域邊緣,一致性數字"
             "同時受兩側系統性偏差影響。")
    L.append("- **授權声明**:SheetSage2 權重 CC BY-NC 4.0、RWC CC BY-NC——"
             "本目錄產物**僅供內部對照、不重新散布**。")
    L.append("")
    L.append("主口徑:ref=SheetSage2、est=本管線(melody.json 最終音符,"
             "非 .mid——§⑥ 偏離 #7 ChordSymbol MIDI 洩漏不影響本對比);"
             "反方向(ref=本管線)見表 B(§9.2 方向性)。")
    L.append("")
    # ---- 表 A:主口徑(ref=SheetSage2)------------------------------------
    L.append("## 表 A — 主口徑(ref=SheetSage2,est=本管線)")
    L.append("")
    L.append("| song | VR | VFA | RPA | RCA | OA "
             "| 事件重疊(SS2→ours,onset±150ms 同 pc) | notes(SS2/ours) |")
    L.append("|---|---|---|---|---|---|---|---|")
    sums = {k: 0.0 for k in ("VR", "VFA", "RPA", "RCA", "OA")}
    n = 0
    for r in rows:
        m = r["primary"]["metrics"]
        for k in sums:
            sums[k] += m[k]
        n += 1
        L.append(f"| {r['song_id']} | {m['VR']} | {m['VFA']} | {m['RPA']} | "
                 f"{m['RCA']} | {m['OA']} | {_ev_txt(m)} | "
                 f"{r['primary']['n_ref_notes']}/{r['primary']['n_est_notes']} |")
    if n:
        L.append(f"| **均值({n} 首)** | {sums['VR']/n:.4f} | {sums['VFA']/n:.4f} | "
                 f"{sums['RPA']/n:.4f} | {sums['RCA']/n:.4f} | {sums['OA']/n:.4f} "
                 f"| — | — |")
    L.append("")
    # ---- 表 B:反口徑(ref=本管線)----------------------------------------
    L.append("## 表 B — 反口徑(ref=本管線,est=SheetSage2;方向性記帳)")
    L.append("")
    L.append("| song | VR | VFA | RPA | RCA | OA "
             "| 事件重疊(ours→SS2,onset±150ms 同 pc) |")
    L.append("|---|---|---|---|---|---|---|")
    sums_r = {k: 0.0 for k in ("VR", "VFA", "RPA", "RCA", "OA")}
    n_r = 0
    for r in rows:
        m = r["reverse"]["metrics"]
        for k in sums_r:
            sums_r[k] += m[k]
        n_r += 1
        L.append(f"| {r['song_id']} | {m['VR']} | {m['VFA']} | {m['RPA']} | "
                 f"{m['RCA']} | {m['OA']} | {_ev_txt(m)} |")
    if n_r:
        L.append(f"| **均值({n_r} 首)** | {sums_r['VR']/n_r:.4f} | "
                 f"{sums_r['VFA']/n_r:.4f} | {sums_r['RPA']/n_r:.4f} | "
                 f"{sums_r['RCA']/n_r:.4f} | {sums_r['OA']/n_r:.4f} | — |")
    L.append("")
    # ---- 用時記帳 ---------------------------------------------------------
    L.append("## 用時記帳(本次實跑墙鐘;秒)")
    L.append("")
    L.append("| song | SheetSage2 推理 | 对比 | 合計 | 狀態 |")
    L.append("|---|---|---|---|---|")
    for r in rows:
        t = r.get("timing") or {}
        infer_s = t.get("ss2_infer_s")
        cmp_s = t.get("compare_s")
        tot = t.get("total_s")
        L.append(f"| {r['song_id']} | "
                 f"{infer_s if infer_s is not None else '重用(未跑)'} | "
                 f"{cmp_s if cmp_s is not None else '—'} | "
                 f"{tot if tot is not None else '—'} | 成功 |")
    for sid in sorted((failures or {}).keys()):
        L.append(f"| {sid} | — | — | — | 失敗(見下) |")
    L.append("")
    if failures:
        L.append("### 失敗明細(錯誤原文)")
        L.append("")
        for sid, why in sorted(failures.items()):
            L.append(f"- **{sid}**:{why}")
        L.append("")
    # ---- key 交叉訊号附錄 ---------------------------------------------------
    L.append("## 附錄 — key 交叉訊号(**非正式、僅交叉訊号**;不進驗收)")
    L.append("")
    L.append("SS2 key 来源:events.json `values.key`(fallback score.abc `K:`);"
             "我們:key = leadsheet.json K-S 估計(`applied`)。"
             "比對=正規化 (tonic, mode) 相等;ABC 裸調名(K:E)預設 major。")
    L.append("")
    L.append("| song | SheetSage2 key | 我們 K-S key | margin | 一致? |")
    L.append("|---|---|---|---|---|")
    any_key = False
    for r in rows:
        kc = r.get("key_crosscheck") or {}
        ours = kc.get("ours") or {}
        ss2_raw = kc.get("ss2_key_raw")
        match = kc.get("match")
        margin = ours.get("margin")
        L.append(f"| {r['song_id']} | {ss2_raw if ss2_raw else '取得失敗'} | "
                 f"{ours.get('applied', '取得失敗')} | "
                 f"{margin if margin is not None else '—'} | "
                 f"{'✓' if match else ('✗' if match is False else '?')} |")
        if ss2_raw or ours:
            any_key = True
    if not any_key:
        L.append("| —(無 key 資料) | — | — | — | — |")
    L.append("")
    L.append("記帳:SheetSage2 產物 = `<out-dir>/<song>/ss2/melody_vocal.mid`;"
             "逐曲明細 = `<out-dir>/<song>/ab-metrics.json`。")
    L.append("")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(L), encoding="utf-8")


# ---------------------------------------------------------------------------
# CLI(§11)
# ---------------------------------------------------------------------------
def _resolve_audio(raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else REPO_ROOT / p


def main(argv: list | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(
        description="階段 3 SheetSage2 A/B(subprocess 独立 venv 推理 + mir_eval 对比)")
    parser.add_argument("--core-dir", type=Path,
                        default=REPO_ROOT / "results" / "stage3-v1",
                        help="核心管線輸出目錄(每首 <song_id>/melody.json)")
    parser.add_argument("--out-dir", type=Path,
                        default=REPO_ROOT / "results" / "stage3-v1-ab",
                        help="A/B 輸出目錄")
    parser.add_argument("--only", default=None, help="逗號分隔 song_id")
    parser.add_argument("--skip-ss2-run", action="store_true",
                        help="SheetSage2 已跑過、只重做对比")
    args = parser.parse_args(argv)

    only = [t.strip() for t in args.only.split(",")] if args.only else None
    if not args.core_dir.is_dir():
        print(f"錯誤:core 目錄不存在:{args.core_dir}", file=sys.stderr)
        return 2
    song_dirs = sorted(p for p in args.core_dir.iterdir()
                       if p.is_dir() and (p / "melody.json").is_file())
    if only:
        song_dirs = [p for p in song_dirs if p.name in only]
        missing = [s for s in only if s not in {p.name for p in song_dirs}]
        if missing:
            print(f"錯誤:core-dir 找不到:{missing}", file=sys.stderr)
            return 2
    if not song_dirs:
        print("錯誤:没有處理目标(core-dir 下无 <song_id>/melody.json)", file=sys.stderr)
        return 2

    rows: list[dict] = []
    failures: dict[str, str] = {}
    for i, sd in enumerate(song_dirs, 1):
        song_id = sd.name
        print(f"[{i}/{len(song_dirs)}] {song_id} …", end=" ", flush=True)
        try:
            melody = json.loads((sd / "melody.json").read_text(encoding="utf-8"))
            audio = _resolve_audio(melody.get("source_audio", ""))
            ss2_dir = args.out_dir / song_id / "ss2"
            ss2_mid = ss2_dir / "melody_vocal.mid"
            fp_file = ss2_dir / ".audio_fp"
            import hashlib as _hl
            _st = audio.stat() if audio.is_file() else None
            _cur_fp = ""
            if _st is not None:
                _h = _hl.sha256()
                _h.update(str(_st.st_size).encode("ascii") + b"\0")
                with audio.open("rb") as _af:
                    _h.update(_af.read(65536))
                    if _st.st_size > 65536:
                        _af.seek(max(0, _st.st_size - 65536))
                        _h.update(_af.read(65536))
                _cur_fp = _h.hexdigest()[:16]
            fp_match = bool(_cur_fp and fp_file.is_file() and fp_file.read_text(encoding="utf-8").strip() == _cur_fp)
            t_infer = None
            if not args.skip_ss2_run and not (ss2_mid.is_file() and fp_match):
                info = run_ss2_infer(audio, ss2_dir)
                if info["exit"] != 0 or not info["melody_vocal_mid"]:
                    raise LeadSheetError(
                        f"SheetSage2 推理失敗(exit={info['exit']}, "
                        f"melody_vocal.mid={info['melody_vocal_mid']})。"
                        f"stderr 末段:{info['stderr_tail']}")
                if _cur_fp:
                    fp_file.write_text(_cur_fp, encoding="utf-8")
                t_infer = info["elapsed_s"]
            if not ss2_mid.is_file():
                raise LeadSheetError(f"缺少 SheetSage2 輸出:{ss2_mid}"
                                     "(跑 stage3_ab.py 不加 --skip-ss2-run)")
            t0 = time.perf_counter()
            r = compare_song(sd, ss2_mid)
            t_cmp = round(time.perf_counter() - t0, 2)
            r["timing"] = {"ss2_infer_s": t_infer, "compare_s": t_cmp,
                           "total_s": round((t_infer or 0.0) + t_cmp, 1)}
            r["key_crosscheck"] = get_key_crosscheck(sd, ss2_dir)
            (args.out_dir / song_id).mkdir(parents=True, exist_ok=True)
            (args.out_dir / song_id / "ab-metrics.json").write_text(
                json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
            rows.append(r)
            m = r["primary"]["metrics"]
            print(f"VR {m['VR']} VFA {m['VFA']} RPA {m['RPA']} RCA {m['RCA']} "
                  f"OA {m['OA']}")
        except (LeadSheetError, OSError, json.JSONDecodeError) as exc:
            failures[song_id] = str(exc)
            print(f"失敗:{exc}")
        except Exception as exc:
            failures[song_id] = f"{type(exc).__name__}: {exc}"
            print(f"失敗:{type(exc).__name__}: {exc}")

    if rows or failures:
        write_ab_report(rows, args.out_dir / "ab-report.md", failures=failures)
        print(f"\nab-report.md → {args.out_dir / 'ab-report.md'}")
    print(f"\n──── aggregate ────\n  成功 {len(rows)}/{len(song_dirs)}")
    for sid, why in sorted(failures.items()):
        print(f"  失敗 {sid}:{why}")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())