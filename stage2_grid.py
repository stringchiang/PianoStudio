"""§5 節拍網格與小節構造域:BPM/拍號估計、輸入小節、和弦段分配與跨線切割。

自 stage2_arrange.py 純機械性拆分(行為零變動)。
兩層小節結構:輸入小節(downbeat 邊界;和弦分配/切割/異常記帳)與
譜小節(uniform ts;記譜)的分離見 design §5。
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass

from stage2_chords import ParsedChord, parse_chord
from stage2_common import ArrangeError


@dataclass(frozen=True)
class Measure:
    """輸入小節(downbeat 邊界;§5:小節數 = len(downbeats))。"""
    index: int          # 1-based
    start_s: float
    end_s: float
    beat0: int          # 首 beat 的絕對索引(含)
    beat1: int          # 末 beat 的絕對索引(不含)


@dataclass(frozen=True)
class Grid:
    bpm: float
    ts: int                       # 拍號分子(分母固定 4;beat=四分音符)
    measures: tuple[Measure, ...]
    per_measure_beats: tuple[int, ...]   # 逐小節實際 beat 數(異常記帳用)
    anomalies: tuple[str, ...]


def estimate_grid(beats: list[float], downbeats: list[float],
                  song_end_s: float) -> Grid:
    """BPM(median IBI)+ 拍號(downbeat 間 beat 數中位数吸附 {2..6})+ 小節(§5)。

    無法吸附(如半速锁定 8)→ 4/4,逐小節實際 beat 數異常全數記帳。
    """
    if len(beats) < 2:
        raise ArrangeError(f"beats 不足(<2),无法建網格:{len(beats)}")
    if not downbeats:
        raise ArrangeError("downbeats 為空,无法建小節")
    ibis = [b - a for a, b in zip(beats, beats[1:])]
    if any(x <= 0 for x in ibis):
        raise ArrangeError("beats 非単調遞増")
    if any(b <= a for a, b in zip(downbeats, downbeats[1:])):
        raise ArrangeError("downbeats 非単調遞増")
    med_ibi = statistics.median(ibis)
    bpm = round(60.0 / med_ibi, 3)

    # downbeat → beat 索引(最近邻;downbeat 應与 beat 同時刻,偏離即報錯)
    db_idx: list[int] = []
    for t in downbeats:
        j = min(range(len(beats)), key=lambda k: abs(beats[k] - t))
        if abs(beats[j] - t) > med_ibi / 2 + 1e-6:
            raise ArrangeError(
                f"downbeat {t:.3f} 无法对到任何 beat(最近偏離 {abs(beats[j]-t):.3f}s)")
        if db_idx and j <= db_idx[-1]:
            raise ArrangeError(
                f"downbeat {t:.3f} 與前一個 downbeat 對映到同一個 beat index {j}（將產生空小節）"
            )
        db_idx.append(j)

    diffs = [b - a for a, b in zip(db_idx, db_idx[1:])]
    med_beats = statistics.median(diffs) if diffs else 4.0
    ts = int(round(med_beats))
    anomalies: list[str] = []
    if ts not in (2, 3, 4, 5, 6):
        anomalies.append(
            f"每小節 beat 數中位数 {med_beats:g} 无法吸附到 {{2,3,4,5,6}} → 用 4/4,"
            f"逐小節實際 beat 數如實記帳(§5;不修 grid)")
        ts = 4
    elif abs(med_beats - ts) > 1e-9:
        anomalies.append(f"每小節 beat 數中位数非整數({med_beats:g})→ 四捨五入為 {ts}")

    measures: list[Measure] = []
    n = len(downbeats)
    for i in range(n):
        t1 = downbeats[i + 1] if i + 1 < n else max(song_end_s, beats[-1] + med_ibi)
        b1 = db_idx[i + 1] if i + 1 < n else len(beats)
        measures.append(Measure(i + 1, float(downbeats[i]), float(t1),
                                db_idx[i], b1))
    per_mb = tuple(m.beat1 - m.beat0 for m in measures)
    n_bad = sum(1 for x in per_mb if x != ts)
    if n_bad:
        ex = ", ".join(f"m{i+1}={x}" for i, x in enumerate(per_mb) if x != ts)[:80]
        anomalies.append(
            f"{n_bad}/{n} 小節實際 beat 數 ≠ {ts}(例:{ex}…);完整清单見 "
            f"arrangement.json grid.per_measure_beats")
    return Grid(bpm, ts, tuple(measures), per_mb, tuple(anomalies))


@dataclass(frozen=True)
class Slice:
    """和弦段在某輸入小節内的子段(跨線切割後,§5)。"""
    measure_index: int
    symbol: str
    parsed: ParsedChord | None    # None = N/X(rest;hold 政策會代入前和弦)
    start_s: float
    end_s: float
    beat0: int          # 覆盖的首 beat(絕對索引;無 beat 時 = beat1)
    beat1: int          # 覆盖的末 beat+1(絕對索引,不含)
    anchor: int         # 節奏錨點 beat(beat0,或無 beat 時吸附的最近 beat)
    snapped: bool = False
    inferred: bool = False        # hold 政策:延續前和弦(推測,§4 必須標記)
    voicing_rh: tuple[int, ...] | None = None
    voicing_lh: tuple[int, ...] = ()
    omitted: tuple[int, ...] = ()


def assign_slices(chords: list[dict], beats: list[float],
                  measures: tuple[Measure, ...],
                  ) -> tuple[list[Slice], list[dict], list[dict], int]:
    """和弦→小節分配 + 跨線切割(§5)。回傳 (slices, cut_points, snap_events,
    unassigned_beats 數)。段内無 beat → 就近吸附(記帳)。"""
    slices: list[Slice] = []
    cut_points: list[dict] = []
    snap_events: list[dict] = []
    covered: set[int] = set()
    for seg in chords:
        s, e = float(seg["start"]), float(seg["end"])
        symbol = seg["chord"]
        parsed = parse_chord(symbol)
        hit_ms = [m for m in measures
                  if m.start_s < e - 1e-9 and m.end_s > s + 1e-9]
        for m in hit_ms:
            sub_s, sub_e = max(s, m.start_s), min(e, m.end_s)
            in_meas = [j for j in range(m.beat0, m.beat1)
                       if sub_s - 1e-9 <= beats[j] < sub_e - 1e-9]
            if in_meas:
                b0, b1, anchor, snapped = in_meas[0], in_meas[-1] + 1, in_meas[0], False
            else:
                cand = list(range(m.beat0, m.beat1))
                if not cand:
                    raise ArrangeError(
                        f"小節 {m.index} 無 beat 且和弦段 {symbol} 跨越它——grid 异常")
                anchor = min(cand, key=lambda j: abs(beats[j] - sub_s))
                b0 = b1 = anchor
                snapped = True
                snap_events.append({"measure": m.index, "symbol": symbol,
                                    "anchor_beat": anchor,
                                    "reason": "段内無 beat→就近吸附(§5)"})
            slices.append(Slice(m.index, symbol, parsed, sub_s, sub_e,
                                b0, b1, anchor, snapped=snapped))
            covered.update(range(b0, b1))
        if len(hit_ms) > 1:
            # 跨小節線 → 在線處切割(後段重新觸發;切割點進 arrangement.json,§5)
            for m in hit_ms[1:]:
                cut_points.append({"measure": m.index, "symbol": symbol,
                                   "at_s": round(m.start_s, 3)})
    unassigned = sum(1 for j in range(len(beats)) if j not in covered)
    return slices, cut_points, snap_events, unassigned
