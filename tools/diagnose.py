"""獨立交叉驗證:用 librosa(不經 BTC/Beat This)核对 JSON 結果。

检查兩件事:
1. tempo/beat:librosa 的 beat tracker 与 Beat This 的 beat grid 是否一致
   (差 2 倍 = 倍速锁拍;差太多 = beat grid 不可靠)
2. 和弦:每个 BTC 和弦段内的实际 chroma 音高内容,是否支持 BTC 给的标签
   (用 24 个三和弦模板比對:根音+大小三和弦)

用法:python diagnose.py <json1> <json2> ...
"""

import json
import sys

import numpy as np
import librosa

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SR = 22050
PC = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

ROOTS = {
    "C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5,
    "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11,
}

# 24 個三和弦模板(根音 x 大/小)
TEMPLATES = [(r, "maj", [0, 4, 7]) for r in range(12)] + \
            [(r, "min", [0, 3, 7]) for r in range(12)]


def core_quality(q: str) -> str | None:
    """BTC 性質 → 大三/小三和弦核心(用于粗比对)。"""
    if q in ("", "maj", "major", "7", "maj7", "6", "maj6", "aug", "sus4", "9", "maj9", "5"):
        return "maj"
    if q in ("min", "m", "minor", "min7", "m7", "min6", "m6", "min9", "m9", "minMaj7", "mMaj7"):
        return "min"
    if q in ("dim", "dim7"):
        return "min"  # dim 根音同 minor,粗比对归小三
    return None


def chroma_fit(chroma: np.ndarray, mask: np.ndarray) -> list[tuple[float, str, str]]:
    """回傳 sorted scores:(分數, 根音名, 大小)。分數 = 和弦内均值 - 和弦外均值。"""
    c = chroma[:, mask].mean(axis=1)
    scores = []
    for r, q, ivs in TEMPLATES:
        on = [(r + i) % 12 for i in ivs]
        off = [p for p in range(12) if p not in on]
        scores.append((float(c[on].mean() - c[off].mean()), PC[r], q))
    scores.sort(key=lambda x: -x[0])
    return scores


def diagnose(json_path: str) -> None:
    data = json.load(open(json_path, encoding="utf-8"))
    audio_path = data["audio"]
    y, sr = librosa.load(audio_path, sr=SR, mono=True)
    dur = len(y) / sr
    print(f"\n===== {json_path.split(chr(92))[-1]} (audio {dur:.1f}s) =====")

    # ---- 1. tempo / beat 交叉验证 ----
    tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr)
    lb_tempo = float(np.atleast_1d(tempo)[0])
    lb_times = librosa.frames_to_time(beat_frames, sr=sr, hop_length=512)
    bt_times = np.array(data["beats"], dtype=float)
    bt_tempo = data.get("tempo_bpm_estimate")

    print(f"tempo:  librosa={lb_tempo:.1f} BPM | Beat This(JSON)={bt_tempo} BPM | "
          f"ratio={bt_tempo / lb_tempo:.2f}" if bt_tempo else f"tempo: librosa={lb_tempo:.1f}")

    if len(bt_times) > 2 and len(lb_times) > 2:
        # 每個 Beat This beat 附近 60ms 内是否有 librosa beat
        d = np.min(np.abs(lb_times[None, :] - bt_times[:, None]), axis=1)
        agree = float((d < 0.06).mean())
        # beat 間距比(偵測倍速/半速)
        bt_ibi = np.median(np.diff(bt_times))
        lb_ibi = np.median(np.diff(lb_times))
        print(f"beat 一致率: {agree * 100:.0f}% 的 Beat This beat 在 librosa beat 60ms 内 | "
              f"IBI 中位数: BT={bt_ibi:.3f}s vs LB={lb_ibi:.3f}s (比 {bt_ibi / lb_ibi:.2f})")
    else:
        print("beat 一致率: 无法计算(beat 数太少)")

    # ---- 2. 和弦 chroma 交叉验证 ----
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr)
    times = librosa.times_like(chroma, sr=sr, hop_length=512)

    n_tested = n_root_ok = n_full_ok = 0
    n_time_total = n_time_nonN = 0.0
    detail_rows = []
    for seg in data["chords"]:
        symbol = seg["chord"]
        s, e = float(seg["start"]), float(seg["end"])
        n_time_total += e - s
        if symbol != "N":
            n_time_nonN += e - s
        if symbol == "N" or (e - s) < 0.4:
            continue  # 留白/碎片不验
        mask = (times >= s) & (times < e)
        if mask.sum() < 2:
            continue
        scores = chroma_fit(chroma, mask)
        top_score, top_root, top_q = scores[0]
        root_s, _, qual = symbol.partition(":")
        btc_root = ROOTS.get(root_s)
        btc_q = core_quality(qual)
        root_ok = btc_root is not None and PC[btc_root] == top_root
        full_ok = root_ok and (btc_q is None or btc_q == top_q)
        n_tested += 1
        n_root_ok += int(root_ok)
        n_full_ok += int(full_ok)
        mark = "OK " if full_ok else ("root" if root_ok else "BAD")
        detail_rows.append(
            f"  [{s:7.2f}-{e:7.2f}] BTC={symbol:<10} chroma_top={top_root}:{top_q:<3} "
            f"score={top_score:.3f}  {mark}"
        )

    print(f"\n和弦验证(段长>=0.4s,共 {n_tested} 段可验):")
    for row in detail_rows[:14]:
        print(row)
    if len(detail_rows) > 14:
        print(f"  ... 其余 {len(detail_rows) - 14} 段省略")
    if n_tested:
        print(f"→ 根音符合率: {n_root_ok}/{n_tested} ({n_root_ok / n_tested * 100:.0f}%)"
              f" | 根音+性质符合率: {n_full_ok}/{n_tested} ({n_full_ok / n_tested * 100:.0f}%)")
    if n_time_total > 0:
        print(f"N(留白)时间占比: {(n_time_total - n_time_nonN) / n_time_total * 100:.0f}%")
    else:
        print("N(留白)时间占比: N/A (空和弦)")


if __name__ == "__main__":
    for p in sys.argv[1:]:
        diagnose(p)