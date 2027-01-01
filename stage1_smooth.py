"""階段 1:和弦時序平滑(HMM/Viterbi)+ beat snapping。

對 stage0 BTC 輸出的兩類已知缺陷做偵測層之上的時序正則化
(規格:Docs/design-stage1-smooth.md,權威):
  1. Flicker 碎片:轉場處 0.1–0.6 s 短和弦段;
  2. 過度分段:例 RWC_P031 輸出 200 段 vs GT 119 段。

方法(規格 §3–§5):
  - 從 BTC 取逐幀後驗(複製 predict() 的 instance 流程,改取
    output_layer.output_projection 的 logits → softmax;padding 幀排除);
  - naive-Bayes 式 HMM:發射 = 模型後驗、轉移 = 對角 p_stay/離對角均勻
    (p_stay=0.95 先驗決定,幾何期望時長 1/(1−p)≈20 幀≈1.85 s);
  - log-domain Viterbi(numpy 自實作,不引入 hmmlearn)→ run-length 分段
    (與 predict() 同一切段邏輯);
  - snap 臂:內部邊界吸附到最近 beat(容差 = 0.5×median-IBI,先驗決定),
    吸附後相鄰同和弦合并、退化段丢弃。

重建驗證(規格 §6):對後驗 argmax 用 predict() 同邏輯重建分段,與 baseline
JSON 逐段比對(標籤全同、邊界差 ≤1 幀);不符 → btc_recon_ok=false、該曲
不寫輸出、exit code 非零(禁止拿失敗曲的「平滑結果」充數)。

輸出(規格 §7):與 stage0 同 schema(chords 換成平滑結果;beats/downbeats/
tempo 自 baseline 複製)+ 新增 `smoothing` 區塊。下游客房(json2lab 只讀
data["chords"])零修改直接用。

用法:
  python stage1_smooth.py --self-test                          # 合成自我測試
  python stage1_smooth.py --only P001,P031,P041                # 煙霧/除錯
  python stage1_smooth.py                                      # 全 100 首
  python stage1_smooth.py --no-snap-arm --out-dir results\\x   # 只跑 HMM 臂

Resume:輸出 JSON 已存在且過 schema 檢查 → 跳過;--force 重跑。
Exit codes:0 全部成功 | 1 有曲失敗(recon 不符/缺檔等,見摘要)| 2 設定錯誤
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
import time
from pathlib import Path

import numpy as np

# Windows 主控台預設 cp950,中文/特殊符號會編碼失敗;强制 UTF-8 + 行緩衝
sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

__version__ = "0.1.0"

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# 复用 stage0 的模型載入(已處理 snapshot_download/sys.path/transformers 5.x 坑)
from stage0_analyze import load_btc, resolve_device  # noqa: E402  (唯讀 import)

# ---------------------------------------------------------------------------
# 常數(規格 §3/§4/§5;超參數紀律見 §9:全部先驗,不得在評估集上掃參)
# ---------------------------------------------------------------------------
TIMESTEP = 108                 # BTC instance 大小(么模型內部約定 _TIMESTEP)
INST_LEN = 10.0                # 特徵窗口秒數(與 predict() 完全一致)
TIME_UNIT = INST_LEN / TIMESTEP  # ≈0.09259 s/幀;么率沿用模型約定 10.8 Hz(§3)
NUM_CHORDS = 170               # large_voca 詞彙:168 root:quality + X + N
P_STAY_DEFAULT = 0.95          # 先驗:幾何期望時長 20 幀≈1.85 s(§4)
MIN_POSTERIOR = 1e-12          # 發射下界(§4:max(p, 1e-12);防 log(0))
RECON_TOL_S = TIME_UNIT + 1e-6  # recon 邊界容忍:1 個 frame_time(§6)

AUDIO_EXTS = (".wav", ".mp3", ".flac", ".ogg", ".oga", ".m4a", ".aac",
              ".aif", ".aiff", ".wma", ".opus")
RE_SONG_ID = re.compile(r"^(?:RWC_)?P(\d{1,4})$", re.IGNORECASE)

# 輸出 JSON 必查欄位(resume 檢查與 §8.1(7) 用)
TOP_LEVEL_KEYS = ("audio", "chords", "beats", "downbeats", "tempo_bpm_estimate",
                  "n_chord_segments", "n_beats", "n_measures", "timing_sec",
                  "meta", "smoothing")
SMOOTHING_KEYS = ("method", "p_stay", "n_states", "frame_duration_s", "n_frames",
                  "n_segments_before", "n_segments_after", "snap",
                  "snap_tolerance_s", "beats_used_for_snap", "btc_recon_ok",
                  "timing_sec")


class SmoothError(Exception):
    """設定/內容錯誤(exit 2 或逐曲失敗紀錄)。"""


# ---------------------------------------------------------------------------
# HMM 元件(規格 §4)
# ---------------------------------------------------------------------------
def build_transition(p_stay: float, k: int) -> np.ndarray:
    """轉移矩阵 A[c', c]:對角 p_stay、離對角均匀 (1−p_stay)/(k−1)。

    均匀離对角 = 不假設計何進行偏好(CoF 等 music-theoretic prior 列為未來
    工作,§4)。列和(=本實作的「從某状态出发」總转移質量)恒為 1。
    """
    if k < 2:
        raise SmoothError(f"狀態數必須 ≥2,實際 {k}")
    if not (0.0 < p_stay <= 1.0):
        raise SmoothError(f"p_stay 必須在 (0,1],實際 {p_stay}")
    a = np.full((k, k), (1.0 - p_stay) / (k - 1), dtype=np.float64)
    np.fill_diagonal(a, p_stay)
    return a


def viterbi(post: np.ndarray, p_stay: float) -> np.ndarray:
    """log-domain Viterbi(§4)。post:[T, K] float64 逐幀後驗(列和≈1)。

    發射 b(c,f) = max(post[f,c], 1e-12);初始分布均匀 log(1/K)。
    numpy 自實作(不引入 hmmlearn);K=170、T≈2–4×10³,逐幀 170×170 广播。
    回傳狀態路徑 [T](int64)。全程 float64,断言無 NaN/inf(§4 數值紀律)。
    """
    post = np.asarray(post, dtype=np.float64)
    if post.ndim != 2:
        raise SmoothError(f"後驗需 2-D [T,K],實際 shape={post.shape}")
    t_frames, k = post.shape
    if t_frames == 0:
        raise SmoothError("後驗為空(T=0)")
    log_a = np.log(build_transition(p_stay, k))            # [K from, K to]
    log_b = np.log(np.maximum(post, MIN_POSTERIOR))
    if not np.isfinite(log_b).all():
        raise SmoothError("後驗含非有限值(NaN/inf)")
    delta = np.log(1.0 / k) + log_b[0]                     # 均匀初始 + 首幀發射
    if not np.isfinite(delta).all():
        raise SmoothError("初始 delta 含非有限值")
    back = np.zeros((t_frames, k), dtype=np.int32)
    for f in range(1, t_frames):
        m = delta[:, None] + log_a                         # [prev, cur]
        back[f] = np.argmax(m, axis=0)
        delta = m.max(axis=0) + log_b[f]
        if not np.isfinite(delta).all():
            raise SmoothError(f"frame {f} 的 delta 含非有限值")
    path = np.zeros(t_frames, dtype=np.int64)
    path[-1] = int(np.argmax(delta))
    for f in range(t_frames - 1, 0, -1):
        path[f - 1] = int(back[f, path[f]])
    return path


def segments_from_path(path: np.ndarray, labels: list,
                       time_unit: float = TIME_UNIT) -> list:
    """狀態路徑 → run-length 分段(與 predict() 同一切段邏輯,§4/§6)。

    相異幀即換段;段時間 = time_unit × 全域幀序號(0-based),round 3 位小數。
    末段 end = time_unit × T(有效幀數,即「最後有效幀之後的邊界」):
    predict() 的結尾條件 i + num_pad == n 在「第一個 padding 幀」触发,
    其全域幀序恰好 = T(實測三曲 baseline 末段 end = tu×T 精確吻合:
    P001 tu×2238、P031 tu×2681、P041 tu×1816)——recon 比對必须一致。
    """
    path = np.asarray(path)
    if path.ndim != 1 or path.size == 0:
        raise SmoothError("狀態路徑为空")
    bounds = [(int(path[0]), 0)]
    for f in range(1, path.size):
        if path[f] != path[f - 1]:
            bounds.append((int(path[f]), f))
    segs: list = []
    for i, (idx, f0) in enumerate(bounds):
        f1 = bounds[i + 1][1] if i + 1 < len(bounds) else int(path.size)
        if f1 <= f0:
            continue                           # 零長度退化段(防御;正常不触发)
        segs.append({"start": round(time_unit * f0, 3),
                     "end": round(time_unit * f1, 3),
                     "chord": labels[idx]})
    return segs


# ---------------------------------------------------------------------------
# 重建驗證(規格 §6)
# ---------------------------------------------------------------------------
def compare_recon(recon: list, baseline: list,
                  tol_s: float = RECON_TOL_S) -> tuple:
    """argmax 重建分段 vs baseline JSON chords。回傳 (ok, 原因)。

    規則(§6):段數相同、標籤序列全同(不允許么率抖動換標籤)、
    每段 start/end 差 ≤ tol_s(1 個 frame_time,容忍 float 舍構邊界抖動)。
    """
    if len(recon) != len(baseline):
        return False, (f"段數不符:recon={len(recon)} baseline={len(baseline)}")
    for i, (r, b) in enumerate(zip(recon, baseline)):
        if r["chord"] != b["chord"]:
            return False, (f"段 {i} 標籤不同:recon={r['chord']!r} "
                           f"baseline={b['chord']!r}")
        for key in ("start", "end"):
            diff = abs(float(r[key]) - float(b[key]))
            if diff > tol_s:
                return False, (f"段 {i} {key} 差 {diff:.4f}s > "
                               f"容忍 {tol_s:.4f}s(recon={r[key]} "
                               f"baseline={b[key]})")
    return True, ""


# ---------------------------------------------------------------------------
# Beat snapping(規格 §5;僅 snap 臂)
# ---------------------------------------------------------------------------
def snap_tolerance(beats: np.ndarray) -> float | None:
    """tol = 0.5 × median(beats diff)(本地自我校準,先驗決定不调,§5)。

    beats 少于 2 個(無法算 IBI)→ None(不吸附,記錄在 metadata)。
    120 BPM 時 IBI=0.5s → tol≈0.25s。
    """
    beats = np.asarray(beats, dtype=float)
    if beats.size < 2:
        return None
    ibis = np.diff(beats)
    ibis = ibis[ibis > 0]
    if ibis.size == 0:
        return None
    return float(0.5 * np.median(ibis))


def snap_segments(segments: list, beats: np.ndarray,
                  tol: float) -> tuple:
    """内部邊界吸附到最近 beat(首段 start、尾段 end 不動,§5)。

    回傳 (snapped_segments, n_moved):
      - |nearest_beat − b| ≤ tol → 平移;否則保留原位;
      - 吸附目標先 round 3 位小數(與輸出時間空間一致,避免舍構後
        相鄰邊界反序);單調性以 np.maximum.accumulate 保证(吸附理論上
        不.cross——tol ≤ 0.5×median-IBI——但防御性处理);
      - 退化段(長度 ≤0)丢弃;相鄰同和弦段合并;時間單調性断言。
    n_moved = 其實際移動的邊界數(= beats_used_for_snap)。
    """
    beats = np.asarray(beats, dtype=float)
    if not segments:
        return [], 0
    if beats.size == 0 or tol is None or tol <= 0.0:
        return [dict(s) for s in segments], 0
    n_moved = 0
    bounds: list = []
    for seg in segments[:-1]:                  # 内部邊界 = 除尾段外的所有 end
        b = float(seg["end"])
        j = int(np.argmin(np.abs(beats - b)))
        nb = round(float(beats[j]), 3)
        if abs(nb - b) > 1e-9:
            if abs(nb - b) <= tol:
                n_moved += 1
                bounds.append(nb)
            else:
                bounds.append(b)
        else:
            bounds.append(nb)                  # 已在 beat 上:不動不計數
    times = np.maximum.accumulate(
        np.asarray([float(segments[0]["start"])] + bounds
                   + [float(segments[-1]["end"])], dtype=float))
    out: list = []
    for i, seg in enumerate(segments):
        s, e = float(times[i]), float(times[i + 1])
        if e <= s:
            continue                           # 退化段丢弃(§5)
        if (out and out[-1]["chord"] == seg["chord"]
                and abs(out[-1]["end"] - s) <= 1e-9):
            out[-1]["end"] = e                 # 相鄰同和弦合并(§5)
        else:
            out.append({"start": s, "end": e, "chord": seg["chord"]})
    # 時間單調性断言(§5):相接、無縫隙/重疊、start<end
    for i, seg in enumerate(out):
        if not (seg["end"] > seg["start"] >= 0.0):
            raise SmoothError(f"吸附後段 {i} 時間非法:{seg}")
        if i + 1 < len(out) and abs(out[i + 1]["start"] - seg["end"]) > 1e-9:
            raise SmoothError(f"吸附後段 {i}/{i + 1} 不相接:{seg} → {out[i + 1]}")
    return out, n_moved


# ---------------------------------------------------------------------------
# BTC 後驗抽取(規格 §3)
# ---------------------------------------------------------------------------
def chord_labels() -> list:
    """idx → 標籤字串清单(0…169);與 predict() 同一個 idx2voca_chord()。

    前置:load_btc() 已把 snapshot 路徑放进 sys.path(否則 ImportError)。
    """
    features = importlib.import_module("btc_src.features")
    voca = features.idx2voca_chord()
    return [voca[i] for i in range(NUM_CHORDS)]


def extract_posteriors(btc, audio_path: Path) -> tuple:
    """取 BTC 逐幀後驗(§3)。回傳 (post, num_pad)。

    - 特徵参数與 predict() 完全一致(song_hz=22050, inst_len=10.0,
      n_bins=144, bins_per_octave=24, hop_length=2048);
    - 正規化用 wrapper 持有的 ckpt mean/std(與 predict() 同值);
    - instance 流程複製 predict():每 108 幀一個 instance 過
      self_attn_layers,再過 output_layer.output_projection 取 logits →
      softmax(modeling_btc.predict() 只回 argmax,後驗要自己取);
    - padding 幀(num_pad = 108 − feat.shape[0] % 108,補零特徵)不進 HMM;
    - 全程 torch.no_grad()。

    post:[n_valid_frames, 170] float64;num_pad:padding 幀數(除錯資訊)。
    """
    import torch

    features = importlib.import_module("btc_src.features")
    feat = features.audio_to_features(
        str(audio_path), sr_target=22050, inst_len=INST_LEN,
        n_bins=144, bins_per_octave=24, hop_length=2048,
    )                                                    # [n_bins, T]
    feat = feat.T                                       # [T, n_bins]
    feat = (feat - btc._mean) / btc._std                # 同 predict() 正規化
    n_valid = int(feat.shape[0])
    if n_valid == 0:
        raise SmoothError(f"{audio_path.name}:特徵為空(音檔太短?)")
    n = TIMESTEP
    num_pad = n - (n_valid % n)
    feat = np.pad(feat, ((0, num_pad), (0, 0)), mode="constant",
                  constant_values=0)
    num_instance = feat.shape[0] // n
    x = torch.tensor(feat, dtype=torch.float32).unsqueeze(0).to(btc._device)
    chunks: list = []
    with torch.no_grad():
        for t in range(num_instance):
            attn_out, _ = btc.model.self_attn_layers(
                x[:, n * t:n * (t + 1), :])
            logits = btc.model.output_layer.output_projection(attn_out)
            # [1, 108, 170];softmax 後驗 = 發射機率的直接来源(§3/§4)
            probs = torch.softmax(logits, dim=-1)
            chunks.append(probs[0].detach().cpu().numpy().astype(np.float64))
    post_all = np.concatenate(chunks, axis=0)           # [num_instance×108, 170]
    post = post_all[:n_valid]                           # padding 幀排除
    if post.shape != (n_valid, NUM_CHORDS):
        raise SmoothError(f"後驗 shape 異常:{post.shape}"
                          f"(預期 ({n_valid}, {NUM_CHORDS}))")
    return post, num_pad


# ---------------------------------------------------------------------------
# 輸出組裝 + schema 檢查(規格 §7)
# ---------------------------------------------------------------------------
def _file_sha256(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def build_output(baseline: dict, baseline_path: Path, chords: list,
                 smoothing: dict) -> dict:
    """stage0 原 schema + smoothing 區塊(§7)。beats/downbeats/tempo 等自
    baseline 複製(不重跑 Beat This,避免 A/B 混入節拍變因)。"""
    meta = {**(baseline.get("meta") or {}), "smoothed_from": str(baseline_path)}
    if baseline_path.is_file():
        meta["baseline_sha256"] = _file_sha256(baseline_path)
    return {
        "audio": baseline.get("audio"),
        "chords": chords,
        "beats": baseline.get("beats"),
        "downbeats": baseline.get("downbeats"),
        "tempo_bpm_estimate": baseline.get("tempo_bpm_estimate"),
        "n_chord_segments": len(chords),
        "n_beats": baseline.get("n_beats"),
        "n_measures": baseline.get("n_measures"),
        "timing_sec": baseline.get("timing_sec"),
        "meta": meta,
        "smoothing": smoothing,
    }


def smoothing_block(p_stay: float, n_frames: int, n_before: int, n_after: int,
                    snap: bool, snap_tolerance_s, beats_used: int,
                    recon_ok: bool, timing_sec: float,
                    extra: dict | None = None) -> dict:
    """§7 的 smoothing 區塊(欄位逐項;extra 可補記無 beats 等例外说明)。"""
    block = {
        "method": "hmm-viterbi",
        "p_stay": p_stay,
        "n_states": NUM_CHORDS,
        "frame_duration_s": round(TIME_UNIT, 5),
        "n_frames": n_frames,
        "n_segments_before": n_before,
        "n_segments_after": n_after,
        "snap": snap,
        "snap_tolerance_s": snap_tolerance_s,
        "beats_used_for_snap": beats_used,
        "btc_recon_ok": recon_ok,
        "timing_sec": timing_sec,
    }
    if extra:
        block.update(extra)
    return block


def validate_output_schema(data) -> list:
    """輸出 JSON schema 檢查(§7 欄位 + §8.1(7) 内容檢查)。回傳問題清单
    (空 = 通過)。供 resume 判断與自我測試共用。"""
    problems: list = []
    if not isinstance(data, dict):
        return ["非 JSON object"]
    for key in TOP_LEVEL_KEYS:
        if key not in data:
            problems.append(f"缺欄位 {key!r}")
    if problems:
        return problems
    chords = data["chords"]
    if not isinstance(chords, list) or not chords:
        problems.append("chords 为空或非 list")
        return problems
    for i, c in enumerate(chords):
        if not isinstance(c, dict) or not {"start", "end", "chord"} <= set(c):
            problems.append(f"chords[{i}] 缺欄位:{c!r}")
            continue
        try:
            s, e = float(c["start"]), float(c["end"])
        except (TypeError, ValueError):
            problems.append(f"chords[{i}] start/end 非數字:{c!r}")
            continue
        if not (e > s):
            problems.append(f"chords[{i}] end<=start:{c!r}")
        if i + 1 < len(chords):
            nxt = chords[i + 1]
            try:
                nxt_s = float(nxt["start"])
                if nxt_s < s - 1e-9:
                    problems.append(f"chords[{i}] 時間不單調:{c!r} → {nxt!r}")
                elif nxt_s < e - 1e-6:
                    problems.append(f"chords[{i}] 與下一段重疊:{c!r} → {nxt!r}")
                elif nxt_s > e + 1e-3:
                    problems.append(f"chords[{i}] 與下一段有縫隙:{c!r} → {nxt!r}")
            except (KeyError, TypeError, ValueError):
                pass  # 已在上一輪報告
    if data.get("n_chord_segments") != len(chords):
        problems.append(f"n_chord_segments={data.get('n_chord_segments')} "
                        f"≠ len(chords)={len(chords)}")
    sm = data["smoothing"]
    if not isinstance(sm, dict):
        problems.append("smoothing 非 object")
    else:
        for key in SMOOTHING_KEYS:
            if key not in sm:
                problems.append(f"smoothing 缺欄位 {key!r}")
    return problems


def output_is_ready(
    path: Path,
    *,
    p_stay: float | None = None,
    snap: bool | None = None,
    baseline_path: Path | None = None,
    audio_path: Path | None = None,
) -> bool:
    """resume 判断:存在、可解析、過 schema 檢查且綁定參數與輸入(§8)。"""
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if validate_output_schema(data):
        return False
    sm = data.get("smoothing") or {}
    meta = data.get("meta") or {}
    if p_stay is not None:
        if not isinstance(sm.get("p_stay"), (int, float)) or isinstance(sm.get("p_stay"), bool):
            return False
        if abs(float(sm["p_stay"]) - float(p_stay)) > 1e-9:
            return False
    if snap is not None and bool(sm.get("snap")) != bool(snap):
        return False
    if baseline_path is not None:
        if meta.get("smoothed_from") not in (baseline_path.name, str(baseline_path)):
            return False
        if baseline_path.is_file():
            if path.stat().st_mtime_ns < baseline_path.stat().st_mtime_ns:
                return False
            if meta.get("baseline_sha256") and meta.get("baseline_sha256") != _file_sha256(baseline_path):
                return False
    if audio_path is not None and audio_path.is_file():
        if path.stat().st_mtime_ns < audio_path.stat().st_mtime_ns:
            return False
    return True


# ---------------------------------------------------------------------------
# 曲目盤點(--only 解析)
# ---------------------------------------------------------------------------
def normalize_song_id(token: str) -> str:
    """P001 / RWC_P001 / p031 → RWC_P001(3 位數正規化)。"""
    m = RE_SONG_ID.match(token.strip())
    if not m:
        raise SmoothError(f"無法解析 song_id:{token!r}"
                          "(接受 P### 或 RWC_P###)")
    return f"RWC_P{int(m.group(1)):03d}"


def find_audio(audio_dir: Path, song_id: str) -> Path | None:
    stem = song_id  # RWC_P###;副档名弹性(與 stage1_rwc 同清單)
    for ext in AUDIO_EXTS:
        p = audio_dir / f"{stem}{ext}"
        if p.is_file():
            return p
    return None


def find_baseline(baseline_dir: Path, song_id: str) -> Path | None:
    p = baseline_dir / f"{song_id}.json"
    return p if p.is_file() else None


# ---------------------------------------------------------------------------
# 單曲處理(一次 BTC 後驗 → 兩臂共用,§8)
# ---------------------------------------------------------------------------
def process_song(song_id: str, audio_path: Path, baseline_path: Path,
                 post: np.ndarray, labels: list, p_stay: float,
                 out_dir: Path, snap_out_dir: Path | None,
                 force: bool) -> dict:
    """单曲完整流程。回傳摘要 dict(含 recon ok/段數 before→after/耗時)。

    recon 失敗(§6):bpm 両臂都不寫輸出(禁止充數),摘要記錄原因。
    """
    t0 = time.perf_counter()
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    baseline_chords = baseline["chords"]
    n_before = len(baseline_chords)
    summary = {"song_id": song_id, "n_frames": int(post.shape[0]),
               "n_before": n_before, "recon_ok": None,
               "n_after_hmm": None, "n_after_snap": None,
               "n_snapped": None, "note": "", "error": ""}

    # -- recon check(§6):argmax → predict() 同邏輯分段 → vs baseline --
    argmax_path = np.argmax(post, axis=1).astype(np.int64)
    recon = segments_from_path(argmax_path, labels)
    ok, reason = compare_recon(recon, baseline_chords)
    summary["recon_ok"] = ok
    if not ok:
        summary["error"] = f"recon 失敗:{reason}"
        print(f"  [錯誤] {song_id}:recon 失敗——{reason}", file=sys.stderr)
        print(f"         不寫出平滑結果(§6 禁止充數)", file=sys.stderr)
        return summary

    # -- HMM 解碼(發射 = 後驗;§4)--
    path = viterbi(post, p_stay)
    hmm_chords = segments_from_path(path, labels)
    summary["n_after_hmm"] = len(hmm_chords)
    hmm_timing = round(time.perf_counter() - t0, 2)

    # -- 寫 HMM 臂 --
    out_path = out_dir / f"{song_id}.json"
    if force or not output_is_ready(
        out_path, p_stay=p_stay, snap=False, baseline_path=baseline_path, audio_path=audio_path
    ):
        out_path.parent.mkdir(parents=True, exist_ok=True)
        doc = build_output(
            baseline, baseline_path, hmm_chords,
            smoothing_block(p_stay, int(post.shape[0]), n_before,
                            len(hmm_chords), snap=False,
                            snap_tolerance_s=None, beats_used=0,
                            recon_ok=True, timing_sec=hmm_timing))
        problems = validate_output_schema(doc)
        if problems:
            raise SmoothError(f"{song_id} HMM 臂輸出未過 schema:{problems}")
        import os as _os, tempfile as _tf
        with _tf.NamedTemporaryFile(mode="w", encoding="utf-8", dir=out_path.parent, prefix=f".{out_path.name}.", suffix=".tmp", delete=False) as _f:
            _tmp = Path(_f.name)
            _f.write(json.dumps(doc, ensure_ascii=False, indent=2))
        _os.replace(_tmp, out_path)

    # -- snap 臂(§5;與 HMM 臂共用同一份後驗/解碼,不重跑模型)--
    if snap_out_dir is not None:
        beats = np.asarray(baseline.get("beats") or [], dtype=float)
        tol = snap_tolerance(beats)
        if tol is None:
            # 無(足)beats → 不吸附;snap 臂等於 hmm 臂,記錄在 metadata(§5)
            snapped = [dict(c) for c in hmm_chords]
            n_snapped = 0
            tol_out = None
            extra = {"snap_note": "beats 不足(<2)→ 不吸附;snap 臂等於 hmm 臂"}
        else:
            snapped, n_snapped = snap_segments(hmm_chords, beats, tol)
            tol_out = round(tol, 5)
            extra = None
        summary["n_after_snap"] = len(snapped)
        summary["n_snapped"] = n_snapped
        snap_out_path = snap_out_dir / f"{song_id}.json"
        if force or not output_is_ready(
            snap_out_path, p_stay=p_stay, snap=True, baseline_path=baseline_path, audio_path=audio_path
        ):
            snap_out_path.parent.mkdir(parents=True, exist_ok=True)
            doc = build_output(
                baseline, baseline_path, snapped,
                smoothing_block(p_stay, int(post.shape[0]), n_before,
                                len(snapped), snap=True,
                                snap_tolerance_s=tol_out,
                                beats_used=n_snapped, recon_ok=True,
                                timing_sec=round(time.perf_counter() - t0, 2),
                                extra=extra))
            problems = validate_output_schema(doc)
            if problems:
                raise SmoothError(f"{song_id} snap 臂輸出未過 schema:{problems}")
            import os as _os, tempfile as _tf
            with _tf.NamedTemporaryFile(mode="w", encoding="utf-8", dir=snap_out_path.parent, prefix=f".{snap_out_path.name}.", suffix=".tmp", delete=False) as _f:
                _tmp = Path(_f.name)
                _f.write(json.dumps(doc, ensure_ascii=False, indent=2))
            _os.replace(_tmp, snap_out_path)

    summary["note"] = f"recon ok | HMM {n_before}→{len(hmm_chords)} 段"
    if snap_out_dir is not None:
        summary["note"] += f" | snap →{summary['n_after_snap']} 段(吸附 {n_snapped})"
    return summary


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def run(args) -> int:
    audio_dir = Path(args.audio_dir)
    baseline_dir = Path(args.baseline_dir)
    out_dir = Path(args.out_dir)
    snap_out_dir = None if args.no_snap_arm else Path(args.snap_out_dir)
    if not audio_dir.is_dir():
        raise SmoothError(f"音檔目錄不存在:{audio_dir}")
    if not baseline_dir.is_dir():
        raise SmoothError(f"baseline JSON 目錄不存在:{baseline_dir}")

    # -- 曲單(--only 精確配對,跳過 --limit 語意;§8)--
    if args.only:
        song_ids = [normalize_song_id(tok) for tok in args.only.split(",")
                    if tok.strip()]
        if not song_ids:
            raise SmoothError("--only 解析後為空")
    else:
        ids: set = set()
        for p in baseline_dir.glob("*.json"):
            try:
                ids.add(normalize_song_id(p.stem))
            except SmoothError:
                continue  # 目錄內非曲號 JSON(如有)忽略
        song_ids = sorted(ids)
        if args.limit is not None:
            if args.limit <= 0:
                raise SmoothError(f"--limit 必須為正整數,實際 {args.limit}")
            song_ids = song_ids[:args.limit]
    if not song_ids:
        raise SmoothError(f"没有處理目标(baseline_dir={baseline_dir})")

    # -- resume 掃描(兩臂分別判斷;§8)--
    todo: list = []
    missing_inputs: list[str] = []
    for song_id in song_ids:
        audio = find_audio(audio_dir, song_id)
        baseline_path = find_baseline(baseline_dir, song_id)
        if audio is None:
            print(f"  [警告] {song_id}:音檔缺({audio_dir})——跳過", file=sys.stderr)
            missing_inputs.append(f"{song_id}:missing_audio")
            continue
        if baseline_path is None:
            print(f"  [警告] {song_id}:baseline JSON 缺({baseline_dir})——跳過",
                  file=sys.stderr)
            missing_inputs.append(f"{song_id}:missing_baseline")
            continue
        hmm_out = out_dir / f"{song_id}.json"
        snap_out = None if snap_out_dir is None else snap_out_dir / f"{song_id}.json"
        hmm_ready = (not args.force) and output_is_ready(
            hmm_out, p_stay=args.p_stay, snap=False, baseline_path=baseline_path, audio_path=audio
        )
        snap_ready = (
            snap_out is not None
            and (not args.force)
            and output_is_ready(
                snap_out, p_stay=args.p_stay, snap=True, baseline_path=baseline_path, audio_path=audio
            )
        )
        if hmm_ready and (snap_out is None or snap_ready):
            print(f"  {song_id}:resume(輸出已存在且過 schema)→ 跳過")
            continue
        todo.append((song_id, audio, baseline_path))
    if not todo:
        if missing_inputs:
            print(f"\n[錯誤] 缺少輸入檔導致無法處理({len(missing_inputs)} 項): {', '.join(missing_inputs[:5])}", file=sys.stderr)
            return 1
        print("\n没有需要处理的曲(全部 resume 完成)。")
        return 0

    print(f"\n待処理 {len(todo)} 首(共盤點 {len(song_ids)};"
          f"p_stay={args.p_stay} device={args.device}"
          f"{'(只 HMM 臂)' if args.no_snap_arm else '(HMM + snap 兩臂)'}")

    # -- 单次 BTC 載入(§8;後驗兩臂共用)--
    device = resolve_device(args.device)
    btc = load_btc(device, large_voca=True)
    labels = chord_labels()

    summaries: list = []
    failures: dict = {}
    for i, (song_id, audio, baseline_path) in enumerate(todo, 1):
        t0 = time.perf_counter()
        print(f"\n[{i}/{len(todo)}] {song_id}({audio.name})")
        try:
            post, num_pad = extract_posteriors(btc, audio)
            print(f"  後驗:{post.shape[0]} 有效幀(padding {num_pad} 幀排除;"
                  f"≈{post.shape[0] * TIME_UNIT:.1f}s)")
            s = process_song(song_id, audio, baseline_path, post, labels,
                             args.p_stay, out_dir, snap_out_dir, args.force)
            s["elapsed_sec"] = round(time.perf_counter() - t0, 1)
            summaries.append(s)
            if s["error"]:
                failures[song_id] = s["error"]
            else:
                print(f"  {s['note']} | 耗時 {s['elapsed_sec']}s")
        except (SmoothError, OSError, json.JSONDecodeError) as exc:
            failures[song_id] = str(exc)
            print(f"  [錯誤] {song_id}:{exc}", file=sys.stderr)

    # -- aggregate(§8 stdout 摘要)--
    print("\n──── aggregate ────")
    ok_summaries = [s for s in summaries if not s["error"]]
    if ok_summaries:
        tot_before = sum(s["n_before"] for s in ok_summaries)
        tot_hmm = sum(s["n_after_hmm"] for s in ok_summaries)
        line = (f"  HMM 臂:Σ段數 {tot_before} → {tot_hmm}"
                f"({(tot_hmm / tot_before - 1) * 100:+.1f}%;"
                f" {len(ok_summaries)} 曲 recon 全過)")
        print(line)
        if snap_out_dir is not None:
            tot_snap = sum(s["n_after_snap"] for s in ok_summaries)
            tot_snapped = sum(s["n_snapped"] or 0 for s in ok_summaries)
            print(f"  snap 臂:Σ段數 {tot_before} → {tot_snap}"
                  f"(共吸附邊界 {tot_snapped} 次)")
    for s in summaries:
        snap_txt = (f" → snap {s['n_after_snap']}"
                    if s["n_after_snap"] is not None else "")
        print(f"  {s['song_id']}:recon={'ok' if s['recon_ok'] else 'FAIL'}"
              f" | {s['n_before']} → HMM {s['n_after_hmm']}{snap_txt}"
              f" | {s.get('elapsed_sec', '?')}s")
    if failures:
        print(f"\n失败 {len(failures)} 首:")
        for sid, why in sorted(failures.items()):
            print(f"  {sid}:{why}")
        return 1
    print("\n全部成功。")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="階段 1:和弦時序平滑(HMM/Viterbi)+ beat snapping"
                    "(規格:Docs/design-stage1-smooth.md)",
    )
    parser.add_argument("--audio-dir", type=Path,
                        default=REPO_ROOT / "Datasets" / "rwc" / "RWC-P",
                        help="RWC 音檔目錄(預設 Datasets\\rwc\\RWC-P)")
    parser.add_argument("--baseline-dir", type=Path,
                        default=REPO_ROOT / "results" / "rwc",
                        help="baseline stage0 JSON 目錄(預設 results\\rwc)")
    parser.add_argument("--out-dir", type=Path,
                        default=REPO_ROOT / "results" / "rwc-smooth",
                        help="HMM 臂輸出目錄(預設 results\\rwc-smooth)")
    parser.add_argument("--no-snap-arm", action="store_true",
                        help="不跑 snap 臂(只輸出 HMM 臂)")
    parser.add_argument("--snap-out-dir", type=Path,
                        default=REPO_ROOT / "results" / "rwc-smooth-snap",
                        help="snap 臂輸出目錄(預設 results\\rwc-smooth-snap)")
    parser.add_argument("--p-stay", type=float, default=P_STAY_DEFAULT,
                        help=f"HMM 自转移機率(先驗 {P_STAY_DEFAULT};§9 禁止"
                             "在評估集上掃參選分)")
    parser.add_argument("--device", default="auto",
                        choices=["auto", "cuda", "cpu"],
                        help="模型運算裝置(預設 auto:CUDA→CPU)")
    parser.add_argument("--limit", type=int, default=None,
                        help="只跑前 N 首(--only 存在時忽略)")
    parser.add_argument("--only", default=None,
                        help="逗號分隔 song_id(P001 或 RWC_P001;精確配對,"
                             "忽略 --limit;煙霧/除錯用)")
    parser.add_argument("--self-test", action="store_true",
                        help="合成自我測試(§8.1 八項;不需音檔/模型)")
    parser.add_argument("--force", action="store_true",
                        help="忽略 resume,全部重跑")
    args = parser.parse_args(argv)

    if args.self_test:
        return run_self_test()
    try:
        return run(args)
    except SmoothError as exc:
        print(f"錯誤:{exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n中斷——resume 状態在磁盤上,直接重跑即可续跑", file=sys.stderr)
        return 130


# ---------------------------------------------------------------------------
# 自我測試(--self-test;規格 §8.1 八項;合成數據,不需音檔/模型/GPU)
# ---------------------------------------------------------------------------
def _synth_posterior(n_frames: int, k: int, blocks: list) -> np.ndarray:
    """合成後驗:[T,K];blocks=[(label_idx, n_frames, confidence), …] 依序串接。

    confidence 幀内:目标類 = confidence、其余均匀分 (1−confidence)/(k−1)。
    適合「明確證據」情境(恒定後驗/交替塊);flicker 尖峰要用
    _spike_posterior(top-2 形状,贴近 BTC 轉場處的實際後驗型態)。
    """
    rows: list = []
    for idx, count, conf in blocks:
        row = np.full(k, (1.0 - conf) / max(k - 1, 1))
        row[idx] = conf
        rows.extend([row] * count)
    post = np.asarray(rows, dtype=np.float64)
    assert post.shape == (n_frames, k)
    return post


def _spike_posterior(n_before: int, spike: int, n_after: int, k: int,
                     base_label: int = 0, spike_label: int = 1,
                     conf: float = 0.9) -> np.ndarray:
    """長 base 段中嵌 spike 幀尖峰的合成後驗(top-2 形状)。

    尖峰幀:spike_label = conf、base_label = 1−conf、其餘類 = 0——
    即「模型在兩個相鄰和弦間搖擺」的真實 flicker 型態(§8.1-3 的
    「後驗 0.9 D」語境: 경쟁假設是 surrounding 的 C)。base 幀:
    base_label = 0.99、其餘均匀。若尖峰把剩餘質量均匀灑到全部 K 類,
    base 類發射会稀薄到 log((1−conf)/(K−1)),转移成本反而压不住尖峰
    ——那不是規格描述的情境。
    """
    rows: list = []
    base_row = np.full(k, 0.01 / max(k - 1, 1))
    base_row[base_label] = 0.99
    spike_row = np.zeros(k)
    spike_row[spike_label] = conf
    spike_row[base_label] = 1.0 - conf
    rows.extend([base_row] * n_before)
    rows.extend([spike_row] * spike)
    rows.extend([base_row] * n_after)
    post = np.asarray(rows, dtype=np.float64)
    assert post.shape == (n_before + spike + n_after, k)
    return post


def run_self_test() -> int:
    n_pass = n_fail = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal n_pass, n_fail
        if ok:
            n_pass += 1
        else:
            n_fail += 1
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}"
              + (f" — {detail}" if detail else ""))

    print(f"stage1_smooth 自我測試(v{__version__});合成數據,不需音檔/模型")
    labels = ["C:maj", "D:maj", "E:maj", "N"]   # 合成 4 類詞彙(K=4)
    k = len(labels)

    # (1) 轉移矩阵列和 = 1(p_stay 任意值;§8.1-1)
    print("\n(1) 轉移矩阵")
    all_ok = True
    details = []
    for p in (0.5, 0.9, 0.95, 0.99, 1.0):
        a = build_transition(p, k)
        row_ok = bool(np.allclose(a.sum(axis=1), 1.0))
        col_ok = bool(np.allclose(a.sum(axis=0), 1.0))
        all_ok &= row_ok and col_ok
        details.append(f"p={p}:{'ok' if row_ok and col_ok else 'BAD'}")
    check("列和/行和恒 =1(p_stay ∈ {0.5,0.9,0.95,0.99,1.0})", all_ok,
          " ".join(details))

    # (2) 恒定後驗 → 單一段、標籤正確(§8.1-2)
    print("\n(2) 恒定後驗")
    post = _synth_posterior(300, k, [(0, 300, 0.99)])
    path = viterbi(post, P_STAY_DEFAULT)
    segs = segments_from_path(path, labels)
    check("單一段且標籤 = C:maj",
          len(segs) == 1 and segs[0]["chord"] == "C:maj",
          f"segs={segs}")
    check("段時間 covering 全幀(0 → time_unit×300,末段 end=tu×T)",
          abs(segs[0]["start"]) < 1e-9
          and abs(segs[0]["end"] - round(TIME_UNIT * 300, 3)) < 1e-9)

    # (3) Flicker 去除 + 突变存活(§8.1-3;「有牙齒」雙向測試)
    print("\n(3) Flicker 去除/强證據存活")
    # 用生產詞彙量 K=170:转移成本 (1−p)/(K−1) 依赖 K,K=4 的合成詞彙
    # 離對角太貴/太便宜都會偏離規格情境;尖峰採 top-2 形状(見
    # _spike_posterior docstring: competor = surrounding 的 C)
    k170 = NUM_CHORDS
    labels170 = ["C:maj", "D:maj"] + [f"L{i}" for i in range(2, k170)]
    # 3a:長 C 段中嵌 3 幀(≈0.28s)D 尖峰(後驗 0.9 D)→ 必须消失
    post = _spike_posterior(200, 3, 197, k170)
    segs = segments_from_path(viterbi(post, P_STAY_DEFAULT), labels170)
    gone = all(s["chord"] != "D:maj" for s in segs)
    check("3 幀 D 尖峰(後驗 0.9 D)被吸收(平滑後無 D 段)",
          gone and len(segs) == 1 and segs[0]["chord"] == "C:maj",
          f"segs={[(s['chord'], s['start'], s['end']) for s in segs]}")
    # 3b:突变測試——尖峰加長到 30 幀(≈2.8s,强證據)→ 必须存活
    post = _spike_posterior(200, 30, 170, k170)
    segs = segments_from_path(viterbi(post, P_STAY_DEFAULT), labels170)
    d_segs = [s for s in segs if s["chord"] == "D:maj"]
    survived = (len(d_segs) == 1 and len(segs) == 3
                and segs[0]["chord"] == "C:maj" and segs[2]["chord"] == "C:maj")
    check("30 幀 D 尖峰(强證據)存活且恰 1 段(測試不是恒過)", survived,
          f"segs={[(s['chord'], s['start'], s['end']) for s in segs]}")

    # (4) 强證據交替(C 2s ↔ D 2s)→ 兩段保留,不過度平滑(§8.1-4)
    print("\n(4) 强證據交替")
    half = 21   # 21 幀 ≈ 1.94s(≈2s)
    post = _synth_posterior(4 * half, k, [(0, half, 0.99), (1, half, 0.99),
                                          (0, half, 0.99), (1, half, 0.99)])
    segs = segments_from_path(viterbi(post, P_STAY_DEFAULT), labels)
    labs = [s["chord"] for s in segs]
    check("C↔D 交替 4 段全保留(無過度平滑)",
          labs == ["C:maj", "D:maj", "C:maj", "D:maj"], f"labels={labs}")

    # (5) Snapping(§8.1-5)
    print("\n(5) Snapping")
    beats = np.arange(0.0, 10.0, 0.5)          # IBI=0.5 → tol=0.25(§5 例)
    tol = snap_tolerance(beats)
    check("tol = 0.5×median-IBI = 0.25", abs(tol - 0.25) < 1e-12, f"tol={tol}")
    segs_in = [{"start": 0.0, "end": 1.1, "chord": "C:maj"},
               {"start": 1.1, "end": 2.4, "chord": "D:maj"}]
    out, moved = snap_segments(segs_in, beats, tol)
    check("邊界距 beat 0.1s(1.1→1.0)→ 吸附",
          abs(out[0]["end"] - 1.0) < 1e-9 and moved == 1,
          f"out={out} moved={moved}")
    # 不吸附 case:beats 間距 1.0s,但显式传 tol=0.25(§8.1-5 的「距 0.4s」
    # 情境——若 tol 由 IBI=1.0 推出会是 0.5,0.4 就吸了;此處测的是 tol 判断本身)
    beats_wide = np.array([0.0, 1.0, 2.0, 3.0])
    segs_in = [{"start": 0.0, "end": 1.4, "chord": "C:maj"},
               {"start": 1.4, "end": 2.4, "chord": "D:maj"}]
    out, moved = snap_segments(segs_in, beats_wide, 0.25)
    check("邊界距最近 beat 0.4s(>tol 0.25)→ 不吸附",
          abs(out[0]["end"] - 1.4) < 1e-9 and moved == 0,
          f"out={out} moved={moved}")
    segs_in = [{"start": 0.0, "end": 1.1, "chord": "C:maj"},
               {"start": 1.1, "end": 2.4, "chord": "D:maj"}]
    out, moved = snap_segments(segs_in, np.array([]), 0.25)
    check("無 beats → 不変換(moved=0)",
          moved == 0 and out == segs_in, f"out={out}")
    check("beats<2 → tol=None", snap_tolerance(np.array([1.0])) is None)
    # 吸附後相鄰同段合并:C D C,兩内部邊界都吸附到 1.0 → D 退化丢弃 + C 合并
    beats2 = np.array([0.0, 0.5, 1.0, 1.5, 2.0])
    segs_in = [{"start": 0.0, "end": 1.0, "chord": "C:maj"},
               {"start": 1.0, "end": 1.2, "chord": "D:maj"},
               {"start": 1.2, "end": 2.0, "chord": "C:maj"}]
    out, moved = snap_segments(segs_in, beats2, 0.25)
    check("吸附致退化段丢弃 + 相鄰同段合并(3 段 → 1 段 C)",
          len(out) == 1 and out[0]["chord"] == "C:maj"
          and abs(out[0]["start"]) < 1e-9 and abs(out[0]["end"] - 2.0) < 1e-9,
          f"out={out} moved={moved}")

    # (6) 数値穩定:随机後驗(含 0 值)→ DP 無 NaN/inf(§8.1-6)
    print("\n(6) 数値穩定")
    rng = np.random.default_rng(20261223)
    post = rng.random((500, k))
    post[rng.random((500, k)) < 0.5] = 0.0     # 大量精确 0(log 下界保護)
    # 每列至少留一個非零元(全 0 列不是合法分布;還原一個 1.0 再正規化)
    for i in np.nonzero(post.sum(axis=1) == 0)[0]:
        post[i, int(rng.integers(k))] = 1.0
    post /= post.sum(axis=1, keepdims=True)
    try:
        path = viterbi(post, P_STAY_DEFAULT)
        finite = bool(np.isfinite(path).all()) and path.shape == (500,)
        check("随机後驗(含 0)→ Viterbi 路徑有限", finite)
        # 直接验证 DP 内部:重跑一次逐幀 delta 检查(與 viterbi 同公式)
        log_a = np.log(build_transition(P_STAY_DEFAULT, k))
        log_b = np.log(np.maximum(post, MIN_POSTERIOR))
        delta = np.log(1.0 / k) + log_b[0]
        ok_all = bool(np.isfinite(delta).all())
        for f in range(1, 500):
            delta = (delta[:, None] + log_a).max(axis=0) + log_b[f]
            ok_all &= bool(np.isfinite(delta).all())
        check("逐幀 delta 全程有限(無 NaN/inf)", ok_all)
    except SmoothError as exc:
        check("随机後驗 → DP 無 NaN/inf", False, str(exc))

    # (7) Schema:輸出 JSON 過 chords 非空/時間單調/start<end(§8.1-7)
    print("\n(7) 輸出 schema")
    chords = [{"start": 0.0, "end": 1.0, "chord": "C:maj"},
              {"start": 1.0, "end": 2.0, "chord": "N"}]
    doc = build_output(
        {"audio": "x.wav", "beats": [0.0, 0.5], "downbeats": [0.0],
         "tempo_bpm_estimate": 120.0, "n_beats": 2, "n_measures": 1,
         "timing_sec": {"chords": 1.0, "beats": 0.5},
         "meta": {"device": "cpu"}},
        Path("baseline.json"), chords,
        smoothing_block(0.95, 100, 5, 2, False, None, 0, True, 0.1))
    problems = validate_output_schema(doc)
    check("合法輸出 → 無問題", problems == [], str(problems))
    check("smoothing 區塊欄位齊(§7 逐項)",
          all(key in doc["smoothing"] for key in SMOOTHING_KEYS))
    check("meta 含 smoothed_from", doc["meta"].get("smoothed_from")
          == "baseline.json", str(doc["meta"]))
    bad = json.loads(json.dumps(doc))
    bad["chords"] = []
    bad["n_chord_segments"] = 0
    check("空 chords → 报問題",
          any("chords 为空" in p for p in validate_output_schema(bad)))
    bad2 = json.loads(json.dumps(doc))
    bad2["smoothing"].pop("p_stay")
    check("smoothing 缺欄位 → 报問題",
          any("p_stay" in p for p in validate_output_schema(bad2)))
    bad3 = json.loads(json.dumps(doc))
    bad3["chords"][1]["start"] = -1.0           # 時間不單調
    check("時間不單調 → 报問題",
          any("不單調" in p for p in validate_output_schema(bad3)))
    bad4 = json.loads(json.dumps(doc))
    bad4["chords"][0]["end"] = 0.0              # end<=start
    check("end<=start → 报問題",
          any("end<=start" in p for p in validate_output_schema(bad4)))

    # (8) Recon 比對逻辑(§8.1-8)
    print("\n(8) Recon 比對")
    base = [{"start": 0.0, "end": 1.0, "chord": "C:maj"},
            {"start": 1.0, "end": 2.0, "chord": "D:maj"}]
    ok, reason = compare_recon([dict(s) for s in base], base)
    check("完全相同分段 → ok", ok, reason)
    diff_label = [dict(base[0]), dict(base[1], chord="E:maj")]
    ok, reason = compare_recon(diff_label, base)
    check("標籤不同 → FAIL", not ok and "標籤不同" in reason, reason)
    diff_edge = [dict(base[0], end=1.0 + TIME_UNIT * 0.5),
                 dict(base[1], start=1.0 + TIME_UNIT * 0.5)]
    ok, reason = compare_recon(diff_edge, base)
    check("邊界差 0.5 幀(≤1 幀容忍)→ ok", ok, reason)
    diff_edge2 = [dict(base[0], end=1.0 + TIME_UNIT * 1.5),
                  dict(base[1], start=1.0 + TIME_UNIT * 1.5)]
    ok, reason = compare_recon(diff_edge2, base)
    check("邊界差 1.5 幀(>1 幀)→ FAIL", not ok and "差" in reason, reason)
    ok, reason = compare_recon(base[:1], base)
    check("段數不同 → FAIL", not ok and "段數不符" in reason, reason)
    # 與 predict() 切段邏輯一致性:合成路徑的段時間 = time_unit×幀序;
    # 末段 end = time_unit×T(第一幀 padding 的全域序;實測 baseline 吻合)
    path = np.array([0, 0, 1, 1, 1, 2, 2])
    segs = segments_from_path(path, labels)
    check("run-length 切段時間 = time_unit×幀序;末段 end=time_unit×T",
          segs == [{"start": 0.0, "end": round(TIME_UNIT * 2, 3), "chord": "C:maj"},
                   {"start": round(TIME_UNIT * 2, 3), "end": round(TIME_UNIT * 5, 3),
                    "chord": "D:maj"},
                   {"start": round(TIME_UNIT * 5, 3), "end": round(TIME_UNIT * 7, 3),
                    "chord": "E:maj"}],
          str(segs))
    # 換段在最後有效幀(T−1)→ 末段仍有 1 幀時長(end=tu×T),不丢失
    path2 = np.array([0, 1])
    segs2 = segments_from_path(path2, labels)
    check("換段在末幀(T−1)→ 末段 1 幀長保留(不丢失、無零長度段)",
          len(segs2) == 2 and segs2[-1]["chord"] == "D:maj"
          and abs(segs2[-1]["end"] - round(TIME_UNIT * 2, 3)) < 1e-9
          and all(s["end"] > s["start"] for s in segs2), str(segs2))

    print(f"\n自我測試總結:{n_pass} 過 / {n_fail} 掛")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n中斷——resume 状態在磁盤上,直接重跑即可续跑", file=sys.stderr)
        sys.exit(130)
