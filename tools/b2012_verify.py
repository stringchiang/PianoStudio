#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""b2012_verify.py — B2012 候選音訊「版本對應驗證」工具（§2.8 五步法之步驟 0/1/2/3/5）。

目的：判斷自行收集的候選音檔 D 是否為「標注者當年聽的那個錄音」
（＝ McGill tuning.csv / bothchroma.csv 所描述的錄音）。

步驟（見 research/stage1-billboard-eval.md §2.8）：
  0. 準備  ：由 research/billboard2012-tracklist.csv 取 mcgill_annotated_duration_s、a4_hz。
  1. 時長  ：|dur(D) − mcgill_annotated_duration_s|；≤±1 s 严格、≤±2 s 宽松。
             verified 閘門採【宽松 ±2 s】（理由見 compose_verified 文件字串）。
  2. A4    ：持續音頻譜峰法（Welch PSD 取峰 → 對 440Hz 12-TET 格之差值 cents
             取「模 100 圓形平均」→ 反推 A4）；與 a4_hz 比，≤±1.5 Hz 通過。
             【2026-12 pilot 修正】A4 降為「警告」：1018 A4 差 2.99 Hz 但和弦結構＋
             恒定平移確認同錄音 → A4 fail 不再单独否决 verified，僅記警告旗標。
  3. chroma：【z-scored same-vs-others margin 法（2026-12 pilot 修正版）】
             舊版 raw L2 cosine 经 pilot 負對照證明無判別力（同曲/他曲皆 0.39–0.54，
             0/5 verified 是 artifact）。新版复现 results/b2012-pilot/diagnostics/
             diag_chroma2.py 已验证的 z-score 方法：
               - 音訊 chroma：librosa chroma_cqt(hop=1024@22050, n_chroma=12,
                 bins_per_octave=36) → 逐列 L2 正規化 → 逐維 z-score（沿時間）。
               - 参考：bothchroma(24 維) → 逐列 L2（【全 24 維】先於切半，順序不可改）
                 → 逐維 z-score → 切兩半 12 維（chroma 0-11、bass 12-23）。
               - 比對：best-shift 平移掃描下「有效帧遮罩的逐帧 12 維內積均值」
                 （＝ diag_chroma2.py 的 np.sum(a*b)/n_frames 公式；【注意】此值為
                 diag scale 的 mean inner product，非有界 Pearson 相关——z 列范數
                 ≈√12，完全匹配時可達 ≈12；pilot 阈值即在此 scale 上校準）。
               - same：候選 vs 自身 id 的参考，搜 ±60 s（复现 pilot 同曲搜索宽度）。
               - others：候選 vs 「distractor 集合」（預設 12 首、确定性取樣、見
                 build_distractor_pool）的参考，搜 ±12 s（复现 pilot 他曲搜索宽度；
                 【設計】same/others 搜索宽度不对称是 pilot 验证过的设计——对称宽搜
                 会让部分异曲的 co-offset 伪影峰（±60 s 下可達 0.85–1.03）淹沒 margin）。
               - margin ＝ same_corr − others_max_corr；
                 通過條件＝same ≥ same_min【預設 0.6】且 margin ≥ margin_min【預設 0.10】。
                 阈值校準依據（pilot 5 首实测，見 results/b2012-pilot/）：
                 同曲 same 0.695–1.333、margin 0.145–0.845（12-pool）；0.15 會拒掉
                 已確認同曲的 1006（margin 0.145）→ 預設降為 0.10，CLI 可調。
               - bothchroma 不可得 → 优雅降級：same_corr=null、verification_mode=degraded、
                 不崩潰、verified 不成立。
  5. 記錄  ：寫 results/b2012-verify/{id}-verify.json（不覆寫 tracklist.csv 原表）。

步驟 4（和弦一致性計分）不在本工具範圍（屬管線評估，見 stage1_evaluate.py）。
【定位】本工具是快速前置過濾；最終仲裁＝§2.8 步驟 4 計分。已知殘餘弱點：±60 s
宽搜下特定「異曲但長段 co-offset」配对可達 same 0.85–1.03（pilot 实測 7/60 wrong-id
@margin0.10 誤收；winsorize/遮罩修正皆無效，見 C:\\Temp\\opencode\\b2012-verifyfix\\
proto_*.py 校準記錄）→ 由 same floor＋步驟 4 計分兜底。

用法：
  .venv\\Scripts\\python.exe tools\\b2012_verify.py --audio <wav> --id <mcgill_id>
  .venv\\Scripts\\python.exe tools\\b2012_verify.py --self-test

已知限制（§2.8）：
  - 99/188 首 MIREX 音檔比標注短 →「候選比標注短」是常見案例；本工具如實回報
    時長差，計分政策（排除/重疊區間計分/邊界 penalty）另行決策。verified=False 但
    chroma_ok=True＋時長超 ±2 s ＝「同曲不同剪輯」信号（如 pilot 1007/1011），
    供管線標記或重疊區計分，非「wrong song」。
  - best-shift 时间不可靠（尖峰噪點，pilot §5）→ 本工具只取 corr 值，不把 shift 当对齐器。
  - z-scored 阈值（0.6/0.10）為 pilot n=5 校準的【初步】值；全量 89 首後应再檢視（CLI 可調）。
"""

from __future__ import annotations

import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import argparse
import csv
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
DEFAULT_TRACKLIST = REPO / "research" / "billboard2012-tracklist.csv"
DEFAULT_FEATURES = REPO / "Datasets" / "mcgill-features"
DEFAULT_OUT = REPO / "results" / "b2012-verify"
FALLBACK_FEATURES = Path(r"C:\Temp\opencode\bb\McGill-Billboard")  # 先前 session 的官方 tarball 解壓本

DUR_STRICT_S = 1.0     # §2.8 步驟 1：严格
DUR_LENIENT_S = 2.0    # §2.8 步驟 1：宽松（verified 閘門見 compose_verified）
A4_TOL_HZ = 1.5        # §2.8 步驟 2（pilot 後：僅警告、不否决）
A4_VETO = False        # pilot 修正：A4 fail → warning only

# 步驟 3（z-scored margin 法）默认阈值——pilot n=5 校準的初步值，CLI 可調：
DEFAULT_SAME_MIN = 0.6       # same_corr 下限（pilot 同曲实测 min 0.695）
DEFAULT_MARGIN_MIN = 0.10    # margin 下限（0.15 會拒 1006@0.145；0.10 全過且留 ~45% 餘裕）
N_DISTRACTORS = 12           # distractor 集合大小（成本/代表性 trade-off 見 build_distractor_pool）
SEARCH_SAME_S = 60.0         # same 搜索半徑（复现 diag_chroma2.py 的 1292 帧）
SEARCH_OTHERS_S = 12.0       # others 搜索半徑（复现 diag_chroma2.py 的 258 帧；不对称是设计）
CHROMA_STRIDE = 1            # 平移步進（1＝复现 diag 实测；4 可加速但可能漏峰）

SR = 22050
HOP = 1024  # 1024/22050 = 0.046440 s，與 McGill bothchroma 格距吻合（Chordino 設定）
MIN_OVERLAP_FRAMES = 10      # 少於此重疊格數的平移不採（diag_chroma2.py 同款下限）


# ---------------------------------------------------------------- 步驟 0：tracklist

def load_tracklist(path: Path) -> dict:
    """讀 research/billboard2012-tracklist.csv → {id: row(dict)}。"""
    rows = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            rows[r["id"].strip()] = r
    return rows


# ---------------------------------------------------------------- 步驟 1：時長

def get_audio_duration(path: Path) -> float:
    import librosa
    return float(librosa.get_duration(path=str(path)))


def check_duration(audio_s: float, expected_s: float) -> dict:
    diff = audio_s - expected_s
    return {
        "audio_s": round(audio_s, 3),
        "expected_s": round(expected_s, 3),
        "diff_s": round(diff, 3),
        "ok_strict": abs(diff) <= DUR_STRICT_S,
        "ok_lenient": abs(diff) <= DUR_LENIENT_S,
    }


# ---------------------------------------------------------------- 步驟 2：A4 指紋

def estimate_a4(y: np.ndarray, sr: int) -> dict:
    """持續音頻譜峰法估 A4。

    Welch PSD 取峰（≥2% 最大峰，至多前 200 峰）→ 每峰對 440Hz 12-TET 格 nearest
    semiTone 的偏差 cents → 偏差 mod 100 取圓形平均（權重＝峰幅度）→ 反推 A4。
    B2012 A4 範圍對應偏移 (−48.2, +49.1) cents，模 100 圓形統計無摺疊歧義。
    """
    from scipy.signal import welch, find_peaks

    out = {"estimated_hz": None, "n_peaks": 0, "note": ""}
    nperseg = min(32768, len(y))
    if nperseg < 2048:
        nperseg = max(256, 1 << int(math.log2(max(len(y), 256))))
    noverlap = nperseg // 2
    freqs, psd = welch(y, fs=sr, nperseg=nperseg, noverlap=noverlap, window="hann")
    if len(psd) < 8 or psd.max() <= 0:
        out["note"] = "spectogram too short or silent"
        return out

    pmax = psd.max()
    pk, _ = find_peaks(psd, height=0.02 * pmax)
    if len(pk) == 0:
        pk = np.array([int(np.argmax(psd))])
    if len(pk) > 200:  # 取幅度前 200 峰
        pk = pk[np.argsort(psd[pk])[-200:]]

    # 拋物線插值取 sub-bin 峰頻
    fs = []
    ws = []
    for i in pk:
        if 0 < i < len(psd) - 1:
            a, b, c = psd[i - 1], psd[i], psd[i + 1]
            denom = a - 2 * b + c
            delta = 0.5 * (a - c) / denom if abs(denom) > 1e-12 else 0.0
            fs.append(freqs[i] + delta * (freqs[1] - freqs[0]))
            ws.append(b)
        else:
            fs.append(freqs[i])
            ws.append(psd[i])
    fs = np.array(fs)
    ws = np.array(ws)
    band = (fs >= 55.0) & (fs <= 4000.0)
    fs, ws = fs[band], ws[band]
    out["n_peaks"] = int(len(fs))
    if len(fs) == 0:
        out["note"] = "no peaks in 55-4000 Hz band"
        return out

    # 對 440Hz 12-TET 格的偏差（cents），mod 100 圓形平均（權重＝峰幅度）
    cents = 1200.0 * np.log2(fs / 440.0)
    dev = cents - 100.0 * np.round(cents / 100.0)  # ∈ (−50, +50]
    theta = 2.0 * np.pi * (dev % 100.0) / 100.0    # cents → 圆域 [0, 2π)
    w = ws / ws.sum()
    mean_sin = float(np.sum(w * np.sin(theta)))
    mean_cos = float(np.sum(w * np.cos(theta)))
    if abs(mean_sin) < 1e-12 and abs(mean_cos) < 1e-12:
        out["note"] = "degenerate circular mean"
        return out
    phi = math.atan2(mean_sin, mean_cos)                        # (−π, π]
    offset_mod100 = (phi % (2.0 * math.pi)) * 100.0 / (2.0 * math.pi)  # [0,100) cents
    if offset_mod100 > 50.0:
        offset_mod100 -= 100.0
    est = 440.0 * 2.0 ** (offset_mod100 / 1200.0)
    out["estimated_hz"] = round(float(est), 3)
    out["offset_cents"] = round(float(offset_mod100), 2)
    if len(fs) < 3:
        out["note"] = "few peaks; estimate unreliable for non-tonal audio"
    return out


def check_a4(est: dict, expected_hz: float) -> dict:
    e = est.get("estimated_hz")
    res = {
        "estimated_hz": e,
        "expected_hz": round(expected_hz, 3),
        "diff_hz": round(abs(e - expected_hz), 3) if e is not None else None,
        "ok": bool(e is not None and abs(e - expected_hz) <= A4_TOL_HZ),
        "n_peaks": est.get("n_peaks", 0),
        "note": est.get("note", ""),
    }
    return res


# ---------------------------------------------------------------- 步驟 3：chroma（z-scored margin 法）

def load_bothchroma(path: Path) -> dict:
    """解析 bothchroma.csv（實測格式：26 欄＝檔名(僅首列)＋時間戳(秒)＋24 維 NNLS chroma）。

    不假設維度：以實際欄數為準；時間欄＝可解析為 float 且遞增的那一欄。
    回傳 {"times": (T,), "chroma": (T,D), "dt_s": float}。
    """
    rows = []
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        for r in csv.reader(f):
            rows.append(r)
    rows = [r for r in rows if len(r) >= 3]
    if not rows:
        raise ValueError(f"empty/malformed bothchroma: {path}")

    # 找時間欄：第 2 欄（index 1）皆為數字的概率最高；實測即為 index 1
    def col_float(idx):
        vals = []
        for r in rows:
            try:
                vals.append(float(r[idx]))
            except (ValueError, IndexError):
                return None
        return np.array(vals)

    tcol = col_float(1)
    if tcol is None:
        raise ValueError(f"no numeric time column in {path}")
    chroma_cols = []
    width = min(len(r) for r in rows)
    for j in range(2, width):
        v = col_float(j)
        if v is not None:
            chroma_cols.append(v)
    if not chroma_cols:
        raise ValueError(f"no numeric chroma columns in {path}")
    C = np.stack(chroma_cols, axis=1)  # (T, D)
    T = len(tcol)
    dt = float(np.median(np.diff(tcol))) if T > 1 else 0.0
    return {"times": tcol[:T], "chroma": C[:T], "dt_s": dt, "n_dims": C.shape[1]}


def compute_audio_chroma(y: np.ndarray, sr: int) -> np.ndarray:
    """librosa chroma_cqt → (T, 12)，逐格 L2 正規化（零帧保持零）。

    注意：librosa 0.11 起頂層捷徑移除，chroma_cqt 在 librosa.feature 下。
    """
    import librosa
    fn = getattr(librosa, "chroma_cqt", None) or librosa.feature.chroma_cqt
    C = fn(y=y, sr=sr, hop_length=HOP, n_chroma=12, bins_per_octave=36)
    C = C.T  # (T, 12)
    norms = np.linalg.norm(C, axis=1, keepdims=True)
    safe = np.where(norms > 1e-9, norms, 1.0)
    return C / safe  # 零帧 → 零向量（後續被遮罩）


def _unit_rows(M: np.ndarray) -> tuple:
    n = np.linalg.norm(M, axis=1, keepdims=True)
    safe = np.where(n > 1e-9, n, 1.0)
    valid = (n[:, 0] > 1e-9)
    return M / safe, valid


def zscore(M: np.ndarray) -> np.ndarray:
    """逐維（pitch class）沿時間標準化：(x − μ_col) / σ_col。σ≤1e-9 的常數欄保持 0。

    diag_chroma2.py 同款；self-test 含 affine 不變性測試（抓 z-score 實作錯誤）。
    """
    mu = M.mean(axis=0, keepdims=True)
    sd = M.std(axis=0, keepdims=True)
    return (M - mu) / np.where(sd > 1e-9, sd, 1.0)


def prep_audio_chroma_z(C_unit: np.ndarray) -> np.ndarray:
    """音訊側前置：C_unit＝compute_audio_chroma 輸出（已逐列 L2）→ 逐維 z-score。

    顺序不可改：先 unit_rows（compute_audio_chroma 內）再 zscore（diag_chroma2.py 顺序）。
    """
    return zscore(C_unit)


def prep_ref_chroma_z(C_raw: np.ndarray) -> list:
    """参考側前置：bothchroma 原始 (T,24) 或 (T,12) → 逐列 L2（【全維】）→ 逐維 z-score
    → 切 12 維半部（24 維時回傳 [chroma 0-11, bass 12-23]；12 維時回傳單元素串列）。

    【顺序不可改】unit_rows 必须在全 24 維上做、再切半——先切半再各自 unit_rows 會
    改變列范數分佈、进而改變 z 分數（diag_chroma2.py 即 24 維 unit→z→split）。
    """
    D = C_raw.shape[1]
    if D not in (12, 24):
        raise ValueError(f"unexpected chroma dim {D} (need 12 or 24)")
    Cu, _ = _unit_rows(C_raw)
    Rz = zscore(Cu)
    return [Rz] if D == 12 else [Rz[:, :12], Rz[:, 12:]]


def best_shift_corr_z(Az: np.ndarray, Bz: np.ndarray, max_shift: int,
                      stride: int = 1, min_overlap_frames: int = MIN_OVERLAP_FRAMES) -> dict:
    """z-scored best-shift 比對（复现 diag_chroma2.py 的 corr0/corr_best_z）。

    输入：Az（音訊, Ta×12）、Bz（参考半部, Tm×12），【皆已 unit_rows→zscore 前置】。
    平移定義：音訊第 i 格 ↔ 参考第 i+s 格；s>0 表音訊落後参考。
    計分：有效帧遮罩（|z| 列和>0；diag 同款——z 後零帧变 −μ/σ 非零向量，遮罩主要
    剔除全零欄退化列）下「逐帧 12 維內積均值」＝ np.sum(a*b)/n_frames。
    【注意】此為 diag scale 的 mean inner product，非有界 Pearson 相关（z 列范數≈√12，
    完全匹配≈12；pilot 阈值 0.6/0.10 即在此 scale 校準）。
    回傳 {"corr": float|None, "shift_frames": int|None, "overlap_frames": int}。
    """
    Ta = len(Az)
    Tm = len(Bz)
    va_ok = np.abs(Az).sum(axis=1) > 0
    vb_ok = np.abs(Bz).sum(axis=1) > 0
    best = {"corr": None, "shift_frames": None, "overlap_frames": 0}
    for s in range(-max_shift, max_shift + 1, max(1, int(stride))):
        i0 = max(0, -s)
        i1 = min(Ta, Tm - s)
        n = i1 - i0
        if n < min_overlap_frames:
            continue
        m = va_ok[i0:i1] & vb_ok[i0 + s:i1 + s]
        nm = int(m.sum())
        if nm < min_overlap_frames:
            continue
        a = Az[i0:i1][m]
        b = Bz[i0 + s:i1 + s][m]
        c = float(np.sum(a * b)) / nm
        if best["corr"] is None or c > best["corr"]:
            best = {"corr": c, "shift_frames": s, "overlap_frames": nm}
    return best


def build_distractor_pool(track_id: str, all_ids, n: int, features_dir: Path):
    """确定性 distractor 集合（可重現、不依赖 RNG 種子）：

    - 取樣：tracklist 全部 id 排序後等距取樣 idx = int(i·N/K), i=0..K−1
      （K=min(n, N−1)）→ 遍歷全 id 範圍、年代多樣（避免「取前 K 個」的早期曲目偏差）。
    - 排除自身：若 track_id 在集合內 → 由排序表順勢補入第一个不在集合内的其他 id。
    - 可用性過濾：跳过無 bothchroma.csv 的 id（記錄 skipped）。
    - 成本：K=12 → 每曲多 12 次 ±12 s 搜索（實測 ~1–2 s/曲）；bothchroma 解析 ~1.8 s/曲，
      89 首全量 ≈ +3 min，可接受，不做磁碟 cache（避免快取失效複雜度）。
    - 代表性：12 首固定集合让 others_max 跨曲可比（同一基線池）；max-of-12 是
      「隨機錯曲」上尾的估計（pilot 用 4 首→本工具 12 首更保守）。
    回傳 (usable_ids, skipped_ids)。
    """
    ids = sorted(all_ids)
    N = len(ids)
    K = max(1, min(int(n), N - 1))
    idxs = [int(i * N / K) for i in range(K)]
    pool, seen = [], set()
    for i in idxs:
        x = ids[i]
        if x not in seen:
            seen.add(x)
            pool.append(x)
    if track_id in pool:
        pool.remove(track_id)
        for cand in ids:
            if cand != track_id and cand not in seen:
                pool.append(cand)
                break
    usable, skipped = [], []
    for pid in pool:
        if (features_dir / pid / "bothchroma.csv").exists():
            usable.append(pid)
        else:
            skipped.append(pid)
    return usable, skipped


def chroma_margin_ok(same_corr, others_max_corr, same_min: float, margin_min: float) -> bool:
    """步驟 3 判定：same ≥ same_min 且 margin ＝ same − others_max ≥ margin_min。

    降級（任一為 None）→ False。self-test 含「same 低于 floor 但 margin 達標 → False」
    的 mutation 測試（抓 AND 邏輯/margin 符號錯誤）。
    """
    if same_corr is None or others_max_corr is None:
        return False
    margin = same_corr - others_max_corr
    return bool(same_corr >= same_min and margin >= margin_min)


def check_chroma(audio_path: Path, track_id: str, tracklist: dict, features_dir: Path,
                 y: np.ndarray, sr: int, same_min: float, margin_min: float,
                 n_distractors: int, search_same_s: float, search_others_s: float,
                 stride: int) -> dict:
    """best-effort：bothchroma＋distractor 可得→數值 same/others/margin；不可得→降級。"""
    res = {
        "available": False,
        "same_corr": None,
        "others_max_corr": None,
        "margin": None,
        "ok": False,
        "same_best_shift_s": None,
        "same_half": None,
        "same_overlap_s": None,
        "per_half": {},
        "distractor_ids": [],
        "n_distractors": 0,
        "distractor_skipped": [],
        "thresholds": {"same_min": same_min, "margin_min": margin_min},
        "search": {"same_s": search_same_s, "others_s": search_others_s,
                   "stride": stride, "min_overlap_frames": MIN_OVERLAP_FRAMES},
        "method": "",
        "note": "",
    }
    bc_path = features_dir / track_id / "bothchroma.csv"
    if not bc_path.exists():
        res["note"] = (f"bothchroma.csv not found under {features_dir / track_id}/ "
                       f"→ step 3 degraded (same_corr=NA)")
        return res

    try:
        bc = load_bothchroma(bc_path)
    except Exception as e:  # 格式異常亦降級、不崩潰
        res["note"] = f"bothchroma parse failed: {e!r} → degraded"
        return res

    C = bc["chroma"]
    D = C.shape[1]
    if D not in (12, 24):
        res["note"] = f"unexpected chroma dim {D} (need 12 or 24) → degraded"
        return res

    pool, skipped = build_distractor_pool(track_id, tracklist.keys(), n_distractors, features_dir)
    res["distractor_ids"] = pool
    res["n_distractors"] = len(pool)
    res["distractor_skipped"] = skipped
    if not pool:
        res["note"] = "no usable distractor references (all missing bothchroma) → degraded"
        return res

    try:
        A_unit = compute_audio_chroma(y, sr)
    except Exception as e:
        res["note"] = f"audio chroma failed: {e!r} → degraded"
        return res

    try:
        Az = prep_audio_chroma_z(A_unit)
        ref_halves = prep_ref_chroma_z(C)
    except Exception as e:
        res["note"] = f"chroma prep failed: {e!r} → degraded"
        return res

    res["available"] = True
    dt = bc["dt_s"] if bc["dt_s"] > 1e-6 else HOP / SR
    ms_same = int(round(search_same_s / dt))
    ms_oth = int(round(search_others_s / dt))
    res["method"] = (f"librosa chroma_cqt(hop={HOP}@{SR}) vs {D}-dim NNLS chroma; "
                     f"unit_rows→per-dim zscore→masked per-frame inner-product mean "
                     f"(diag_chroma2.py scale, not bounded in [-1,1]); "
                     f"same ±{search_same_s:.0f}s vs others ±{search_others_s:.0f}s "
                     f"(asymmetric by design); best of two 12-dim halves; "
                     f"stride={stride}, min_overlap={MIN_OVERLAP_FRAMES} frames")

    # ---- same：候選 vs 自身 id 参考（±60 s，兩半部取較佳）----
    same_best = {"corr": None, "shift_frames": None, "overlap_frames": 0, "half": None}
    for hi, half in enumerate(ref_halves):
        r = best_shift_corr_z(Az, half, ms_same, stride)
        hn = ("chroma(0-11)" if hi == 0 else "bass(12-23)") if len(ref_halves) > 1 else "chroma"
        res["per_half"].setdefault(hn, {})["same"] = (
            round(r["corr"], 4) if r["corr"] is not None else None)
        if r["corr"] is not None and (same_best["corr"] is None or r["corr"] > same_best["corr"]):
            same_best = {**r, "half": hn}

    if same_best["corr"] is None:
        res["note"] = (f"no overlap ≥ {MIN_OVERLAP_FRAMES} frames between audio and "
                       f"reference (audio too short?) → same_corr=NA")
        return res

    res["same_corr"] = round(float(same_best["corr"]), 4)
    res["same_best_shift_s"] = round(same_best["shift_frames"] * dt, 3)
    res["same_half"] = same_best["half"]
    res["same_overlap_s"] = round(same_best["overlap_frames"] * dt, 1)

    # ---- others：候選 vs distractor 集合参考（±12 s，全 ref×全半部取最大）----
    others_max = None
    others_max_ref = None
    for pid in pool:
        try:
            bc_p = load_bothchroma(features_dir / pid / "bothchroma.csv")
            halves_p = prep_ref_chroma_z(bc_p["chroma"])
        except Exception:
            res["distractor_skipped"].append(pid)
            continue
        per_ref_best = None
        for hi, half_p in enumerate(halves_p):
            r = best_shift_corr_z(Az, half_p, ms_oth, stride)
            if r["corr"] is None:
                continue
            if per_ref_best is None or r["corr"] > per_ref_best[0]:
                hn = ("chroma(0-11)" if hi == 0 else "bass(12-23)") if len(halves_p) > 1 else "chroma"
                per_ref_best = (r["corr"], hn)
        if per_ref_best is not None:
            res["per_half"].setdefault("distractors", {})[pid] = round(per_ref_best[0], 4)
            if others_max is None or per_ref_best[0] > others_max:
                others_max = per_ref_best[0]
                others_max_ref = pid

    if others_max is None:
        res["note"] = "no distractor reference comparable (all failed) → others_max=NA"
        return res

    res["others_max_corr"] = round(float(others_max), 4)
    res["margin"] = round(float(same_best["corr"]) - float(others_max), 4)
    res["ok"] = chroma_margin_ok(same_best["corr"], others_max, same_min, margin_min)
    if not res["ok"]:
        why = []
        if same_best["corr"] < same_min:
            why.append(f"same {same_best['corr']:.3f} < {same_min}")
        if res["margin"] < margin_min:
            why.append(f"margin {res['margin']:.3f} < {margin_min}")
        res["note"] = ("chroma margin check failed (" + "; ".join(why) +
                       ") → likely different version/song or edit")
    return res


# ---------------------------------------------------------------- 步驟 5：記錄＋主流程

def compose_verified(dur_ok: bool, chroma_ok: bool) -> bool:
    """verified ＝ 時長閘門 ∧ chroma z-scored margin 通過。

    - 時長閘門＝【宽松 ±2 s】（verify_track 传入 dur["ok_lenient"]）。選擇理由：
      (1) §2.8 本身定義 ±2 s 為宽松带；
      (2) 严格 ±1 s 會以 0.06 s 之差拒掉 1016（pilot z-diag 強分離＋計分 78.93% @shift0
          確認同錄音）——過脆；
      (3) ±2 s 涵蓋同母帶不同剪輯的頭尾裁剪差異，同时仍排除結構性不同长度的 rip
          （pilot 1007 −4.72 s、1011 TV rip +14.57 s 都正確落在此閘門外）；
      (4) 下游政策（project-state「漂移曲重疊區計分＋標記不直接排除」）需要的是
          「verified=False 但 chroma_ok=True」这个信号，而非一律排除——本工具如实分开回報。
    - A4 【不在】驗證合取式中（pilot 修正：1018 A4 差 2.99 Hz 但確認同錄音）→
      A4 fail 僅記 a4_warning 旗標＋warnings。
    - chroma 降級（same_corr=NA）→ chroma_ok=False → verified 不成立
      （verification_mode="degraded" 明示不確定性）。
    """
    return bool(dur_ok and chroma_ok)


def verify_track(audio_path: Path, track_id: str, tracklist: dict,
                 features_dir: Path, out_dir: Path,
                 same_min: float = DEFAULT_SAME_MIN, margin_min: float = DEFAULT_MARGIN_MIN,
                 n_distractors: int = N_DISTRACTORS, search_same_s: float = SEARCH_SAME_S,
                 search_others_s: float = SEARCH_OTHERS_S,
                 stride: int = CHROMA_STRIDE) -> dict:
    import librosa  # noqa: F401 (确保可 import，错误早爆)

    if track_id not in tracklist:
        raise KeyError(f"id {track_id!r} not in tracklist {DEFAULT_TRACKLIST.name}")
    row = tracklist[track_id]
    expected_dur = float(row["mcgill_annotated_duration_s"])
    expected_a4 = float(row["a4_hz"])

    y, sr = librosa.load(str(audio_path), sr=SR, mono=True)
    if len(y) == 0:
        raise ValueError(f"empty audio: {audio_path}")

    notes = []
    warnings = []
    dur_s = get_audio_duration(audio_path)
    dur = check_duration(dur_s, expected_dur)
    if not dur["ok_lenient"]:
        notes.append(f"candidate duration differs from annotated reference by {dur['diff_s']:+}s "
                     f"(>±{DUR_LENIENT_S:.0f}s) → different edit/trim or different rip; "
                     f"if chroma_ok=True this means 'same song, different edit length' "
                     f"(pipeline: overlap-interval scoring + flag, per project-state policy)")
    elif not dur["ok_strict"]:
        notes.append(f"duration within ±{DUR_LENIENT_S:.0f}s but >±{DUR_STRICT_S:.0f}s "
                     f"(minor edit/trim?)")

    a4 = check_a4(estimate_a4(y, sr), expected_a4)
    a4_warning = not a4["ok"]
    if a4_warning:
        warnings.append(f"A4 fingerprint mismatch (est {a4['estimated_hz']} Hz vs expected "
                        f"{a4['expected_hz']} Hz, diff {a4['diff_hz']} Hz > ±{A4_TOL_HZ}) — "
                        f"WARNING ONLY, not a veto (pilot: dense old recordings can be "
                        f"oversensitive; 1018 case confirmed same recording despite 2.99 Hz)")

    chroma = check_chroma(audio_path, track_id, tracklist, features_dir, y, sr,
                          same_min, margin_min, n_distractors,
                          search_same_s, search_others_s, stride)
    if not chroma["available"]:
        notes.append("chroma step degraded (same_corr=NA) → verified cannot be established")

    chroma_ok = chroma["ok"]
    verified = compose_verified(dur["ok_lenient"], chroma_ok)

    result = {
        "id": track_id,
        "title": row.get("title"),
        "artist": row.get("artist"),
        "audio": str(audio_path),
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tool": "tools/b2012_verify.py (§2.8 steps 0/1/2/3/5; z-scored margin chroma, 2026-12 pilot fix)",
        # ---- 任務指定欄位 ----
        "verified": verified,
        "duration_ok": dur["ok_lenient"],       # verified 實際使用的閘門（宽松）
        "a4_ok": a4["ok"],
        "a4_warning": a4_warning,               # A4 fail 旗標（僅警告、不否决）
        "same_corr": chroma["same_corr"],
        "others_max_corr": chroma["others_max_corr"],
        "margin": chroma["margin"],
        "chroma_ok": chroma_ok,
        # ---- 細節 ----
        "verification_mode": "full" if chroma["available"] else "degraded",
        "duration": dur,
        "a4": a4,
        "chroma": chroma,
        "thresholds": {"duration_gate": "lenient",
                       "duration_strict_s": DUR_STRICT_S,
                       "duration_lenient_s": DUR_LENIENT_S,
                       "a4_tol_hz": A4_TOL_HZ,
                       "a4_veto": A4_VETO,
                       "chroma_same_min": same_min,
                       "chroma_margin_min": margin_min,
                       "distractor_n": n_distractors},
        "warnings": warnings,
        "notes": notes,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{track_id}-verify.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    result["_out_path"] = str(out_path)
    return result


def print_summary(r: dict) -> None:
    c = r["chroma"]
    same_s = f"{r['same_corr']}" if r["same_corr"] is not None else "NA"
    oth_s = f"{r['others_max_corr']}" if r["others_max_corr"] is not None else "NA"
    mar_s = f"{r['margin']:+}" if r["margin"] is not None else "NA"
    print(f"[id {r['id']}] {r['title']} — {r['artist']}")
    print(f"  audio      : {r['audio']}")
    print(f"  duration   : {r['duration']['audio_s']}s vs {r['duration']['expected_s']}s "
          f"(diff {r['duration']['diff_s']:+}s) → strict={r['duration']['ok_strict']} "
          f"lenient={r['duration_ok']} (gate)")
    a4 = r["a4"]
    print(f"  A4         : est={a4['estimated_hz']}Hz vs {a4['expected_hz']}Hz "
          f"(diff {a4['diff_hz']}) → ok={r['a4_ok']}"
          f"{' [WARNING only]' if r['a4_warning'] else ''} (peaks={a4['n_peaks']})")
    print(f"  chroma     : same={same_s} others_max={oth_s} margin={mar_s} "
          f"half={c['same_half']} shift={c['same_best_shift_s']}s → ok={r['chroma_ok']} "
          f"(mode={r['verification_mode']})")
    print(f"  verified   : {r['verified']} (duration lenient ∧ chroma margin; A4 warning-only)")
    for w in r["warnings"]:
        print(f"  warning    : {w}")
    for n in r["notes"]:
        print(f"  note       : {n}")
    print(f"  wrote      : {r.get('_out_path')}")


# ---------------------------------------------------------------- 自我測試

def _write_sine(path: Path, freq_hz: float, dur_s: float, sr: int = 44100) -> None:
    import soundfile as sf
    t = np.arange(int(round(dur_s * sr))) / sr
    # 加 envelope 避免 click（不影響基頻）
    env = np.minimum(1.0, np.minimum(t / 0.05, (dur_s - t) / 0.05))
    x = 0.8 * env * np.sin(2 * np.pi * freq_hz * t)
    sf.write(str(path), x.astype(np.float32), sr, subtype="PCM_16")


def _synth_progression(rng, T: int, roots_kinds, seed_off: int) -> np.ndarray:
    """合成和弦進行矩陣 (T,12)：三和弦模板循環＋逐欄振盪（確保每欄有方差）＋噪聲。"""
    def triad(root, kind):
        v = np.zeros(12)
        v[root] = 1.0
        v[(root + 4) % 12] = 0.8 if kind == "maj" else 0.7
        v[(root + 7) % 12] = 0.9
        return v
    P = np.stack([triad(r, k) for r, k in roots_kinds] * (T // len(roots_kinds) + 1))[:T]
    for j in range(12):
        P[:, j] += 0.25 * np.sin(2 * np.pi * np.arange(T) * (1 + (j + seed_off) % 3) / T
                                 + j * 0.7 + seed_off)
    P += 0.05 * rng.standard_normal((T, 12))
    return P


def self_test(features_dir: Path, out_dir: Path) -> int:
    """合成音訊＋mutation 測試。回傳 exit code（0＝全過）。"""
    import librosa  # noqa: F401
    results = []  # (name, ok, detail)

    def record(name, ok, detail=""):
        results.append((name, bool(ok), detail))
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))

    tmp = out_dir / "selftest-wavs"
    tmp.mkdir(parents=True, exist_ok=True)
    wav_a4 = tmp / "sine_440p7_5s.wav"     # A4＝440.707（id 1002 的 a4_hz）
    wav_off = tmp / "sine_435_5s.wav"      # 偏移 5.7Hz → A4 檢查必須 FAIL
    _write_sine(wav_a4, 440.707, 5.0)
    _write_sine(wav_off, 435.0, 5.0)

    print("== b2012_verify self-test ==")
    print("-- 步驟1 時長判定（合成 5.000s wav）--")
    d0 = check_duration(5.000, 5.000)
    record("T01 duration exact match → strict ok", d0["ok_strict"])
    d1 = check_duration(5.800, 5.000)
    record("T02 duration diff +0.8s → strict ok", d1["ok_strict"])
    d2 = check_duration(6.500, 5.000)
    record("T03 duration diff +1.5s → strict FAIL / lenient ok",
           (not d2["ok_strict"]) and d2["ok_lenient"])
    d3 = check_duration(10.000, 5.000)
    record("T04 [mutation] duration diff +5.0s → FAIL", not d3["ok_strict"])

    print("-- 步驟2 A4 指紋（合成正弦波）--")
    ya, sra = librosa.load(str(wav_a4), sr=SR, mono=True)
    est_a = estimate_a4(ya, sra)
    a_ok = est_a["estimated_hz"] is not None and abs(est_a["estimated_hz"] - 440.707) <= A4_TOL_HZ
    record("T05 A4 440.707Hz tone → est within ±1.5Hz",
           a_ok, f"est={est_a['estimated_hz']} peaks={est_a['n_peaks']}")
    yb, srb = librosa.load(str(wav_off), sr=SR, mono=True)
    est_b = estimate_a4(yb, srb)
    record("T06 [mutation] 435Hz tone vs expected 440.707 → FAIL",
           est_b["estimated_hz"] is None
           or abs(est_b["estimated_hz"] - 440.707) > A4_TOL_HZ,
           f"est={est_b['estimated_hz']}")
    record("T07 [mutation] 440.707Hz tone vs expected 446.0 → FAIL",
           not (est_a["estimated_hz"] is not None and abs(est_a["estimated_hz"] - 446.0) <= A4_TOL_HZ))

    print("-- 步驟3 zscore 函數單元（抓 z-score 實作錯誤）--")
    try:
        rng_z = np.random.default_rng(11)
        M = rng_z.standard_normal((500, 12)) * np.array([3.0, 0.4, 2.0, 0.7, 1.5, 0.3,
                                                         2.5, 0.6, 1.2, 0.5, 1.8, 0.9]) \
            + np.array([0.5, -0.2, 0.8, 0.1, -0.4, 0.3, 0.6, -0.1, 0.4, 0.2, -0.3, 0.7])
        Z = zscore(M)
        mean_ok = bool(np.all(np.abs(Z.mean(axis=0)) < 1e-8))
        std_ok = bool(np.all(np.abs(Z.std(axis=0) - 1.0) < 1e-8))
        # affine 不變性：zscore(a·M+b) == zscore(M)（a>0）——若 z-score 被移除或只減均值
        # 不除標準差（或軸用錯），此測試紅
        Z2 = zscore(3.0 * M + 0.7)
        aff_ok = bool(np.allclose(Z, Z2, atol=1e-8))
        # 常數欄守衛：不崩潰、该欄保持 0、其他欄不變
        M2 = M.copy()
        M2[:, 0] = 5.0
        Z3 = zscore(M2)
        const_ok = bool(np.all(np.abs(Z3[:, 0]) < 1e-12) and np.allclose(Z3[:, 1:], Z[:, 1:], atol=1e-8))
        record("T09a zscore: zero-mean/unit-std per col + affine invariant + const-col guard",
               mean_ok and std_ok and aff_ok and const_ok,
               f"mean_ok={mean_ok} std_ok={std_ok} affine_ok={aff_ok} const_ok={const_ok}")
    except Exception as e:
        record("T09a zscore unit tests", False, repr(e))

    print("-- 步驟3 z-scored best-shift 比對機械（合成 z 空間平移回收）--")
    try:
        rng_s = np.random.default_rng(13)
        Az0 = zscore(rng_s.standard_normal((600, 12)))
        self_c = best_shift_corr_z(Az0, Az0, 5)["corr"]
        k = 43  # ~2 s
        Bz0 = np.zeros_like(Az0)
        Bz0[k:] = Az0[:-k]  # Bz[j] = Az[j−k] → 音訊第 i 格 ↔ 参考第 i+k 格 → 回收 s=+k
        r = best_shift_corr_z(Az0, Bz0, 60)
        record("T09b shift recovery in z-space (|s−k|≤2, corr≥0.8×self)",
               r["corr"] is not None and abs(r["shift_frames"] - k) <= 2
               and r["corr"] >= 0.8 * self_c,
               f"corr={r['corr']:.3f} s={r['shift_frames']} (expect {+k}) self={self_c:.3f}")
    except Exception as e:
        record("T09b shift recovery", False, repr(e))

    print("-- 步驟3 teeth：z-score 是判別力來源（shared-bias 合成；抓「z 被移除」mutation）--")
    try:
        rng_t = np.random.default_rng(7)
        T = 800
        P1 = _synth_progression(rng_t, T, [(0, "maj"), (9, "min"), (5, "maj"), (7, "maj")], 0)
        P2 = _synth_progression(rng_t, T, [(2, "maj"), (11, "min"), (7, "maj"), (4, "maj")], 1)
        U1, U2 = _unit_rows(np.abs(P1))[0], _unit_rows(np.abs(P2))[0]
        c = np.array([0.6, 0.2, 0.5, 0.15, 0.55, 0.25, 0.45, 0.2, 0.5, 0.25, 0.4, 0.15])
        # 共享 bias c（同 Era 曲目的 mean chroma 偏好）＋不同進行：
        #   raw/unit cosine 下 same/diff 皆高（pilot 負對照失敗的復現）；
        #   z-score 移除每欄均值後才有分離。
        A = U1 + c
        Aprime = U1 + 0.8 * c + 0.03 * rng_t.standard_normal((T, 12))
        B = U2 + c
        # 走【工具同一前置函數】：若有人從 prep_* 移除 zscore，margin_z 会塌到 margin_noz → 紅
        Au, Apu, Bu = _unit_rows(A)[0], _unit_rows(Aprime)[0], _unit_rows(B)[0]
        Azp = prep_audio_chroma_z(Au)
        A2zp = prep_audio_chroma_z(Apu)
        Bzp = prep_audio_chroma_z(Bu)
        ms = 258
        same_z = best_shift_corr_z(Azp, A2zp, ms)["corr"]
        diff_z = best_shift_corr_z(Azp, Bzp, ms)["corr"]
        margin_z = same_z - diff_z
        # mutant 路徑（无 z-score）：unit_rows 直接比
        same_n = best_shift_corr_z(Au, Apu, ms)["corr"]
        diff_n = best_shift_corr_z(Au, Bu, ms)["corr"]
        margin_n = same_n - diff_n
        record("T09c [teeth] z-scored margin ≫ no-z margin (z removal collapses separation)",
               margin_z >= 0.5 and margin_n <= 0.25 and (margin_z - margin_n) >= 0.5,
               f"margin_z={margin_z:.3f} (same={same_z:.3f} diff={diff_z:.3f}) "
               f"margin_noz={margin_n:.3f} (same={same_n:.3f} diff={diff_n:.3f})")
    except Exception as e:
        record("T09c teeth", False, repr(e))

    print("-- 步驟3 音訊側 chroma 萃取（librosa API Regression 測試）--")
    try:
        A = compute_audio_chroma(ya, sra)  # ya = 440.707Hz 正弦（5s）
        mean_profile = A.mean(axis=0)
        dom_bin = int(np.argmax(mean_profile))
        nonzero_frac = float((np.abs(A).sum(axis=1) > 0).mean())
        # 440.707Hz ≈ A4 → pitch class 9（C=0）；非零帧占比应高（持续音）
        record("T09d chroma_cqt on A4 tone → (T,12), dominant bin=9(A), non-zero frames ≥80%",
               A.ndim == 2 and A.shape[1] == 12 and dom_bin == 9 and nonzero_frac >= 0.8,
               f"shape={A.shape} dom_bin={dom_bin} nonzero={nonzero_frac:.2f}")
    except Exception as e:
        record("T09d chroma_cqt on A4 tone", False, repr(e))

    print("-- 步驟3 判定函數 mutation（抓 margin 符號/AND 邏輯/边界錯誤）--")
    try:
        sm, mm = DEFAULT_SAME_MIN, DEFAULT_MARGIN_MIN
        cases = [
            ("same=0.5 (<floor) margin=0.2 (≥0.15) → False [same floor 不可棄]",
             chroma_margin_ok(0.5, 0.3, sm, mm), False),
            ("same=0.7 margin=0.16 → True",
             chroma_margin_ok(0.7, 0.54, sm, mm), True),
            ("same=0.7 margin=0.08 → False",
             chroma_margin_ok(0.7, 0.62, sm, mm), False),
            ("same=0.75 margin==margin_min 边界(0.25, 精確二進位) → True",
             chroma_margin_ok(0.75, 0.50, sm, 0.25), True),
            ("same=None (degraded) → False",
             chroma_margin_ok(None, 0.3, sm, mm), False),
            ("others=None → False",
             chroma_margin_ok(0.7, None, sm, mm), False),
        ]
        all_ok = True
        detail = []
        for name, got, want in cases:
            ok = (got == want)
            all_ok = all_ok and ok
            detail.append(f"{name.split(' → ')[0]}:{'ok' if ok else f'got={got}'}")
        record("T09e chroma_margin_ok decision table (6 cases)", all_ok, "; ".join(detail))
    except Exception as e:
        record("T09e decision table", False, repr(e))

    print("-- 步驟3 降級路徑（無 bothchroma）--")
    st_out = out_dir / "selftest-results"
    tl_min = {"999999": {"title": "SYNTH", "artist": "SELFTEST",
                         "mcgill_annotated_duration_s": "5.0", "a4_hz": "440.707",
                         "chart_date": "", "chart_row": ""}}
    try:
        r = verify_track(wav_a4, "999999", tl_min, DEFAULT_FEATURES, st_out)
        ok = (r["same_corr"] is None and r["others_max_corr"] is None and r["margin"] is None
              and r["verification_mode"] == "degraded" and not r["verified"]
              and any("degraded" in n for n in r["notes"]))
        record("T08 missing bothchroma → same_corr=NA, degraded, verified=False, no crash", ok,
               f"mode={r['verification_mode']} verified={r['verified']}")
    except Exception as e:
        record("T08 missing bothchroma → degraded, no crash", False, repr(e))

    print("-- 步驟3+5 真實資料整合（pilot 音檔可得時；否則 SKIP）--")
    audio_root = REPO / "Datasets" / "b2012-audio"
    try:
        tl_real = load_tracklist(DEFAULT_TRACKLIST)
    except Exception as e:
        tl_real = None
        print(f"  (tracklist unavailable: {e!r})")

    def real_case(name, tid, wav, expect):
        if tl_real is None or tid not in tl_real or not wav.exists() \
                or not (DEFAULT_FEATURES / tid / "bothchroma.csv").exists():
            record(name, True, "SKIP — pilot audio/features not available on this machine")
            return
        try:
            r = verify_track(wav, tid, tl_real, DEFAULT_FEATURES, st_out)
            ok, detail = expect(r)
            record(name, ok, detail)
        except Exception as e:
            record(name, False, repr(e))

    def expect_1006_correct(r):
        ok = (r["chroma_ok"] and r["same_corr"] >= DEFAULT_SAME_MIN
              and r["margin"] >= DEFAULT_MARGIN_MIN and r["verified"])
        return ok, (f"same={r['same_corr']} others={r['others_max_corr']} "
                    f"margin={r['margin']} verified={r['verified']}")

    def expect_1006_wrong_id(r):
        # [mutation] 給錯的 reference id（1006 音檔 vs 1052 参考）→ 必須判不通過
        ok = (not r["chroma_ok"]) and (not r["verified"]) and r["same_corr"] < DEFAULT_SAME_MIN
        return ok, (f"same={r['same_corr']} others={r['others_max_corr']} "
                    f"margin={r['margin']} chroma_ok={r['chroma_ok']} verified={r['verified']}")

    def expect_1018_a4_warning(r):
        # A4 fail（~3 Hz）但 chroma 通過 → verified 仍 True＋警告旗標
        ok = (r["verified"] and r["a4_warning"] and not r["a4_ok"]
              and r["chroma_ok"] and len(r["warnings"]) > 0)
        return ok, (f"a4_ok={r['a4_ok']} a4_warning={r['a4_warning']} "
                    f"margin={r['margin']} verified={r['verified']}")

    def expect_1016_lenient(r):
        # 時長 −1.06s：strict FAIL、lenient OK → verified 必须 True（宽松閘門 teeth）
        ok = (r["verified"] and r["duration_ok"] and not r["duration"]["ok_strict"]
              and r["chroma_ok"])
        return ok, (f"diff={r['duration']['diff_s']}s strict={r['duration']['ok_strict']} "
                    f"lenient={r['duration_ok']} verified={r['verified']}")

    real_case("T09f-1 1006 correct id → chroma ok + verified", "1006",
              audio_root / "1006" / "1006.wav", expect_1006_correct)
    real_case("T09f-2 [mutation] 1006 audio vs WRONG id 1052 → chroma FAIL", "1052",
              audio_root / "1006" / "1006.wav", expect_1006_wrong_id)
    real_case("T09f-3 1018 A4 fail + chroma pass → verified True + a4_warning", "1018",
              audio_root / "1018" / "1018.wav", expect_1018_a4_warning)
    real_case("T09f-4 1016 duration −1.06s (strict fail) → verified True (lenient gate)",
              "1016", audio_root / "1016" / "1016.wav", expect_1016_lenient)

    print("-- 步驟5 verified 邏輯組裝（compose_verified 單元測試）--")
    cases = [
        ("T10a dur ok + chroma ok → True",
         compose_verified(True, True), True),
        ("T10b [mutation] dur fail → False",
         compose_verified(False, True), False),
        ("T10c [mutation] chroma fail → False",
         compose_verified(True, False), False),
        ("T10d [mutation] both fail → False",
         compose_verified(False, False), False),
    ]
    for name, got, want in cases:
        record(name, got == want, f"got={got} want={want}")
    # A4 不在合取式中（結構性保證）：compose_verified 簽名無 a4 參數
    import inspect
    sig_ok = "a4" not in inspect.signature(compose_verified).parameters
    record("T10e compose_verified has no a4 parameter (A4 cannot veto)", sig_ok,
           f"params={list(inspect.signature(compose_verified).parameters)}")

    n_pass = sum(1 for _, ok, _ in results if ok)
    n_fail = sum(1 for _, ok, _ in results if not ok)
    print(f"== summary: {n_pass}/{len(results)} PASS, {n_fail} FAIL ==")
    return 0 if n_fail == 0 else 1


# ---------------------------------------------------------------- CLI

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--audio", type=Path, help="候選音檔 wav")
    ap.add_argument("--id", type=str, help="McGill id（tracklist 內）")
    ap.add_argument("--self-test", action="store_true", help="合成自我測試（含 mutation）")
    ap.add_argument("--tracklist", type=Path, default=DEFAULT_TRACKLIST)
    ap.add_argument("--features-dir", type=Path, default=DEFAULT_FEATURES)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--same-min", type=float, default=DEFAULT_SAME_MIN,
                    help=f"same_corr 下限（pilot 校準預設 {DEFAULT_SAME_MIN}）")
    ap.add_argument("--margin-min", type=float, default=DEFAULT_MARGIN_MIN,
                    help=f"margin 下限（pilot 校準預設 {DEFAULT_MARGIN_MIN}）")
    ap.add_argument("--n-distractors", type=int, default=N_DISTRACTORS,
                    help=f"distractor 集合大小（預設 {N_DISTRACTORS}）")
    ap.add_argument("--search-same-s", type=float, default=SEARCH_SAME_S,
                    help=f"same 搜索半徑秒（預設 {SEARCH_SAME_S}）")
    ap.add_argument("--search-others-s", type=float, default=SEARCH_OTHERS_S,
                    help=f"others 搜索半徑秒（預設 {SEARCH_OTHERS_S}；不对称是 pilot 验证设计）")
    ap.add_argument("--stride", type=int, default=CHROMA_STRIDE,
                    help=f"平移步進格數（預設 {CHROMA_STRIDE}＝复现 diag；4 加速但可能漏峰）")
    args = ap.parse_args(argv)

    if args.self_test:
        return self_test(args.features_dir, args.out_dir)

    if not args.audio or not args.id:
        ap.error("need --audio and --id (or --self-test)")
    if not args.audio.exists():
        print(f"ERROR: audio not found: {args.audio}", file=sys.stderr)
        return 2

    tracklist = load_tracklist(args.tracklist)
    try:
        r = verify_track(args.audio, args.id, tracklist, args.features_dir,
                         args.out_dir, args.same_min, args.margin_min,
                         args.n_distractors, args.search_same_s, args.search_others_s,
                         args.stride)
    except KeyError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"ERROR: verification failed: {e!r}", file=sys.stderr)
        return 2
    print_summary(r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
