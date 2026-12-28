"""stage0 JSON → MIREX .lab 轉換器(RWC-Pop / MIREX 五詞彙計分用)。

輸入:stage0_analyze.py 輸出 JSON(`chords: [{start, end, chord}, …]`,秒,Harte)。
輸出:.lab(tab 分隔三欄 `start end chord`,秒,%.3f),可直接被
`stage1_evaluate.py` 的 `load_lab` 消費(相接、無縫隙、無重疊、標籤合法)。

轉換規則(2026-12-22 實測依據見 research/stage1-rwc-runner.md):
  1. 標籤驗證:每個和弦標籤過 `mir_eval.chord.validate_chord_label`
     (與 harness `load_lab` 同一函數)。實測 results\\ 全部 7 首 stage0 JSON
     (1205 事件、74 unique 標籤)100% 合法;BTC 純根音記法(`F`、`A#`)被
     mir_eval 解析為 major(CHORD_RE 的 quality 部可選;`split()` 文件:
     'C' -> ['C', 'maj', {}, '1']),故**不需要映射表**。
     非法標籤 → 明確報錯(索引+時間+標籤+全部例,不吞),不寫出任何輸出。
  2. 縫隙填 N:相鄰段之間的縫隙填 `N`(不 hold 前和弦——那會偏置分數)。
     <1ms 的縫隙視為浮點噪聲,直接吸附邊界(不插 N 段;3 位小數空間下
     插了也會退化)。
  3. 重疊處理:前段 end 修剪至後段 start(後者和弦佔勝);修剪後退化則丢弃。
  4. 負時間/退化段:丢弃並計數(有 --shift-seconds 時先做全局平移 t → t − S,
     平移後完全低於 0 的段丢弃)。
  5. 頭尾不補丁:輸出自首段起、末段止;harness `adjust_intervals` 會裁剪到
     GT 範圍並在範圍外補 N,故轉換器不需要(也不应该)知道 GT。
  6. 寫入前自我檢查格式化後的輸出(三欄、end>start、相鄰邊界在 3 位小數
     空間精確相等);不過則報錯不寫檔。

用法:
  python tools\\json2lab.py results\\RWC_P001.json -o results\\rwc-pred\\RWC_P001.lab
  python tools\\json2lab.py in.json --shift-seconds 0.25   # 全局平移 t → t − 0.25
  python tools\\json2lab.py --self-test                    # 合成自我測試(不需音檔)

Exit codes:0 成功 | 1 內容錯誤(非法標籤/空 chords/結構問題)| 2 IO/用法錯誤
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
from pathlib import Path

# line_buffering:redirect 时 stdout 預設块缓冲会错乱日志顺序;行缓冲保证与终端一致
sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import mir_eval.chord  # noqa: E402

__version__ = "0.1.0"

# 縫隙 < 1ms:視為浮點噪聲,吸附邊界而非插 N 段
# (3 位小數格式化空間裡,長度 <0.001 的 N 段可能退化為 end<=start,被 load_lab 拒绝)
MIN_GAP_FOR_N = 1e-3


class ConvertError(Exception):
    """轉換失敗(內容錯誤);訊息含具體原因(檔:索引/行)。"""


# ---------------------------------------------------------------------------
# 解析與驗證
# ---------------------------------------------------------------------------
def load_chords(path: Path) -> list:
    """讀 stage0 JSON,回傳 [(start, end, chord), …];結構問題 → ConvertError。"""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConvertError(f"無法讀取 JSON {path}:{exc}") from exc
    except json.JSONDecodeError as exc:
        raise ConvertError(f"JSON 解析失敗 {path}:{exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("chords"), list):
        raise ConvertError(
            f"{path}: 找不到 chords 串列——这不是 stage0_analyze.py 的輸出?"
        )
    chords = data["chords"]
    if not chords:
        raise ConvertError(f"{path}: chords 為空——沒有可轉換的内容")
    clean = []
    for i, c in enumerate(chords):
        if not isinstance(c, dict):
            raise ConvertError(f"{path}: chords[{i}] 不是 object:{c!r}")
        for key in ("start", "end", "chord"):
            if key not in c:
                raise ConvertError(f"{path}: chords[{i}] 缺欄位 {key!r}:{c!r}")
        try:
            s, e = float(c["start"]), float(c["end"])
        except (TypeError, ValueError) as exc:
            raise ConvertError(
                f"{path}: chords[{i}] start/end 非數字:{c!r}"
            ) from exc
        if not math.isfinite(s) or not math.isfinite(e):
            raise ConvertError(f"{path}: chords[{i}] start/end 非有限數:{c!r}")
        lab = c["chord"]
        if not isinstance(lab, str):
            raise ConvertError(f"{path}: chords[{i}] chord 非字串:{lab!r}")
        clean.append((s, e, lab))
    return clean


def validate_labels(chords: list, source: Path) -> None:
    """全部標籤過 validate_chord_label;有非法者收集後一次報錯(不吞)。"""
    bad = []
    for i, (s, e, lab) in enumerate(chords):
        try:
            mir_eval.chord.validate_chord_label(lab)
        except mir_eval.chord.InvalidChordException as exc:
            bad.append((i, s, e, lab, str(exc)))
    if bad:
        lines = [
            f"  chords[{i}] {s:.3f}→{e:.3f} {lab!r}({exc})"
            for i, s, e, lab, exc in bad[:20]
        ]
        if len(bad) > 20:
            lines.append(f"  …另有 {len(bad) - 20} 個")
        raise ConvertError(
            f"{source}:{len(bad)}/{len(chords)} 個和弦標籤非法"
            f"(mir_eval.chord.validate_chord_label):\n" + "\n".join(lines)
        )


# ---------------------------------------------------------------------------
# 區間處理:平移 → 截斷 → 排序 → 修剪重疊 → 補縫隙(N)/吸附
# ---------------------------------------------------------------------------
def convert_chords(chords: list, shift: float = 0.0) -> tuple:
    """回傳 (intervals, stats);intervals=[(start, end, label), …] 已排序、相接、無重疊。"""
    import math
    if not math.isfinite(float(shift)):
        raise ConvertError(f"--shift-seconds 必須為有限數值，實際 {shift!r}")
    stats = {
        "n_in": len(chords),
        "shift": shift,
        "dropped_nonpositive": 0,   # 平移後完全 <=0(含輸入即退化)→ 丢弃
        "overlaps_trimmed": 0,
        "gaps_filled": 0,           # 插 N 段的縫隙數
        "gap_seconds": 0.0,         # 插 N 的總時長
        "tiny_gaps_snapped": 0,     # <1ms 吸附(不插 N)
    }
    # 1) 平移 + 負時間截斷
    shifted = []
    for s, e, lab in chords:
        if not (math.isfinite(float(s)) and math.isfinite(float(e))):
            raise ConvertError(f"輸入區間含非有限時間: ({s!r}, {e!r}, {lab!r})")
        s2, e2 = s - shift, e - shift
        if e2 <= 0.0:
            stats["dropped_nonpositive"] += 1
            continue
        if s2 < 0.0:
            s2 = 0.0
        if e2 <= s2:  # 平移後退化(理論上只在輸入本身退化時发生)
            stats["dropped_nonpositive"] += 1
            continue
        shifted.append((s2, e2, lab))
    # 2) defensively 排序(輸入應已單調;stable sort 保留同 start 的輸入順序)
    shifted.sort(key=lambda t: (t[0], t[1]))
    # 3) 重疊修剪 + 4) 縫隙處理(逐段與輸出尾段對齊;尾段被吞沒时继续往前检查)
    out: list = []
    for s, e, lab in shifted:
        while out:
            ps, pe, plab = out[-1]
            if s < pe:  # 重疊:前段 end 修剪到本段 start(後者佔勝)
                stats["overlaps_trimmed"] += 1
                if s <= ps:  # 前段被完全吞沒 → 丢弃前段,继续检查更早的段
                    out.pop()
                    continue
                out[-1] = (ps, s, plab)  # 修剪成相接
                break
            gap = s - pe
            if gap >= MIN_GAP_FOR_N:
                out.append((pe, s, "N"))  # 縫隙填 N(不 hold 前和弦)
                stats["gaps_filled"] += 1
                stats["gap_seconds"] += gap
            elif gap > 0:
                out[-1] = (ps, s, plab)  # <1ms:吸附邊界(不插 N,避免 3 位小數退化)
                stats["tiny_gaps_snapped"] += 1
            break  # gap == 0 或已處理:直接相接
        out.append((s, e, lab))
    stats["n_out"] = len(out)
    return out, stats


# ---------------------------------------------------------------------------
# 格式化 + 自我檢查 + 寫入
# ---------------------------------------------------------------------------
def _fmt(v: float) -> str:
    if v == 0:
        v = 0.0  # -0.0 正規化(避免 "-0.000" 與 "0.000" 字串不一致)
    return f"{v:.3f}"


def format_lab(intervals: list) -> str:
    """格式化為 .lab 文本,並自我檢查(三欄、end>start、相鄰邊界精確相等)。"""
    lines = [f"{_fmt(s)}\t{_fmt(e)}\t{lab}" for s, e, lab in intervals]
    # 自我檢查:在「格式化空間」驗證(load_lab 看的就是這些字串)
    prev_end: float | None = None
    for lineno, line in enumerate(lines, 1):
        fields = line.split()
        if len(fields) != 3:
            raise ConvertError(f"自我檢查失敗:第 {lineno} 欄數 !=3:{line!r}")
        s, e = float(fields[0]), float(fields[1])
        import math
        if not (math.isfinite(s) and math.isfinite(e)):
            raise ConvertError(f"自我檢查失敗:第 {lineno} 行含非有限時間:{line!r}")
        if e <= s:
            raise ConvertError(
                f"自我檢查失敗:第 {lineno} 行 end<=start(3 位小數退化):{line!r}"
            )
        if prev_end is not None and abs(s - prev_end) > 1e-9:
            kind = "縫隙" if s > prev_end else "重疊"
            raise ConvertError(
                f"自我檢查失敗:第 {lineno} 行{kind}"
                f"(prev_end={prev_end:.3f} start={s:.3f}):{line!r}"
            )
        prev_end = e
    return "\n".join(lines) + "\n"


def convert_file(in_path: Path, out_path: Path, shift: float = 0.0) -> dict:
    """JSON → .lab 完整流程;回傳 stats(含輸出資訊)。內容錯誤 → ConvertError。"""
    in_path, out_path = Path(in_path), Path(out_path)
    chords = load_chords(in_path)
    validate_labels(chords, in_path)
    intervals, stats = convert_chords(chords, shift)
    if not intervals:
        raise ConvertError(f"{in_path}:處理後沒有任何區間(全部被丢弃)")
    text = format_lab(intervals)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        out_path.write_text(text, encoding="utf-8")
    except OSError as exc:
        raise ConvertError(f"無法寫出 {out_path}:{exc}") from exc
    stats.update({
        "in": str(in_path),
        "out": str(out_path),
        "span_start": intervals[0][0],
        "span_end": intervals[-1][1],
        "labels_valid": len(chords),
    })
    return stats


def print_stats(stats: dict) -> None:
    dur = stats["span_end"] - stats["span_start"]
    print(
        f"[json2lab] {Path(stats['in']).name} → {Path(stats['out']).name} | "
        f"輸入 {stats['n_in']} 段 → 輸出 {stats['n_out']} 段"
        f"(縫隙填 N {stats['gaps_filled']} 個/{stats['gap_seconds']:.3f}s,"
        f"<1ms 吸附 {stats['tiny_gaps_snapped']},"
        f"重疊修剪 {stats['overlaps_trimmed']},"
        f"丢弃 {stats['dropped_nonpositive']})"
    )
    shift_note = f" | 平移 −{stats['shift']:.3f}s" if stats["shift"] else ""
    print(
        f"  span {stats['span_start']:.3f}→{stats['span_end']:.3f}s"
        f"({dur:.3f}s){shift_note} | "
        f"標籤 {stats['labels_valid']}/{stats['labels_valid']} 通過 validate_chord_label"
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="stage0 JSON → MIREX .lab 轉換器(縫隙填 N、標籤驗證、自我檢查)",
    )
    parser.add_argument("input", type=Path, nargs="?",
                        help="stage0_analyze.py 輸出 JSON")
    parser.add_argument("-o", "--output", type=Path, default=None,
                        help="輸出 .lab(預設:輸入同名 .lab,同目錄)")
    parser.add_argument("--shift-seconds", type=float, default=0.0,
                        help="全局平移 t → t − S(秒;S>0 = 預測整體比 GT 晚,"
                             "需提前對齊;平移後低於 0 的部分截斷)")
    parser.add_argument("--self-test", action="store_true",
                        help="合成自我測試(縫隙/重疊/邊界/非法標籤;不需音檔)")
    args = parser.parse_args(argv)

    if args.self_test:
        return run_self_test()

    if args.input is None:
        parser.error("需要輸入 JSON(或使用 --self-test)")
    out_path = args.output or args.input.with_suffix(".lab")
    try:
        stats = convert_file(args.input, out_path, args.shift_seconds)
    except ConvertError as exc:
        print(f"錯誤:{exc}", file=sys.stderr)
        return 1
    print_stats(stats)
    return 0


# ---------------------------------------------------------------------------
# 自我測試(--self-test;合成 case,不需音檔/GT)
# ---------------------------------------------------------------------------
def _self_test_load_lab():
    """載入 repo 根目錄的 stage1_evaluate.load_lab(唯讀;驗證輸出的標準路径)。"""
    repo_root = Path(__file__).resolve().parent.parent
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    import stage1_evaluate  # noqa: E402  (harness 唯讀,不改)
    return stage1_evaluate.load_lab


def run_self_test() -> int:
    n_pass = n_fail = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal n_pass, n_fail
        if ok:
            n_pass += 1
        else:
            n_fail += 1
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))

    load_lab = _self_test_load_lab()
    print(f"json2lab 自我測試(v{__version__});load_lab 來自 stage1_evaluate(唯讀)")

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)

        def make_json(name: str, chords: list) -> Path:
            p = td / name
            p.write_text(json.dumps({"audio": "synthetic", "chords": chords}),
                         encoding="utf-8")
            return p

        def c(s, e, lab):
            return {"start": s, "end": e, "chord": lab}

        # (a) 縫隙 → 填 N,輸出過 load_lab
        print("\n(a) 縫隙填 N")
        p = make_json("gap.json", [c(0.0, 1.0, "C:maj"), c(2.0, 3.0, "D:min")])
        out = td / "gap.lab"
        stats = convert_file(p, out, 0.0)
        check("縫隙填了 1 個 N 段", stats["gaps_filled"] == 1,
              f"gaps_filled={stats['gaps_filled']}")
        text = out.read_text(encoding="utf-8")
        check("N 段內容正確(1.000→2.000 N)", "1.000\t2.000\tN" in text, text.replace("\n", " | "))
        ivs, labs = load_lab(out)
        check("輸出過 load_lab 且 N 在正確位置",
              labs == ["C:maj", "N", "D:min"], f"labels={labs}")

        # (b) 重疊 → 修剪(後者佔勝),輸出過 load_lab
        print("\n(b) 重疊修剪")
        p = make_json("ovl.json", [c(0.0, 2.0, "C:maj"), c(1.0, 3.0, "D:min")])
        out = td / "ovl.lab"
        stats = convert_file(p, out, 0.0)
        check("重疊修剪計數=1", stats["overlaps_trimmed"] == 1)
        ivs, labs = load_lab(out)
        check("修剪後相接且標籤保留",
              labs == ["C:maj", "D:min"] and abs(ivs[0][1] - 1.0) < 1e-9
              and abs(ivs[1][0] - 1.0) < 1e-9,
              f"ivs={ivs.tolist()} labels={labs}")

        # (c) 邊界 case:首段不補頭、平移截斷、完全負區間丢弃、空 chords 報錯
        print("\n(c) 邊界 case")
        p = make_json("bounds.json", [
            c(5.0, 6.0, "C:maj"),          # 首段從 5s 起:不補頭
            c(99.0, 100.0, "D:min"),       # 末段到 100s:不補尾
        ])
        out = td / "bounds.lab"
        stats = convert_file(p, out, 0.0)
        check("頭尾不補丁(span 5.000→100.000)",
              abs(stats["span_start"] - 5.0) < 1e-9 and abs(stats["span_end"] - 100.0) < 1e-9)
        load_lab(out)  # 應不拋錯
        check("不補丁輸出仍過 load_lab", True)

        p = make_json("neg.json", [
            c(0.5, 1.5, "C:maj"),          # shift 1.0 → -0.5→0.5 截斷為 0→0.5
            c(3.0, 4.0, "D:min"),          # shift 1.0 → 2→3
            c(-2.0, -1.0, "E:min"),        # shift 0 → 保留;shift 後若 <=0 丢弃
        ])
        out = td / "neg.lab"
        stats = convert_file(p, out, 1.0)   # C:maj 截斷;E:min → -3→-2 丢弃
        check("平移截斷:首段钳到 0、負區間丢弃",
              stats["dropped_nonpositive"] == 1 and abs(stats["span_start"]) < 1e-9,
              f"dropped={stats['dropped_nonpositive']} span_start={stats['span_start']}")
        ivs, labs = load_lab(out)
        check("截斷後輸出過 load_lab", labs[:1] == ["C:maj"], f"labels={labs}")

        p = make_json("empty.json", [])
        try:
            convert_file(p, td / "empty.lab", 0.0)
            check("空 chords 報錯", False, "未拋錯")
        except ConvertError as exc:
            check("空 chords 報錯", "chords 為空" in str(exc), str(exc)[:60])

        # (d) 非法標籤 → 明確報錯、不寫檔
        print("\n(d) 非法標籤")
        p = make_json("bad.json", [
            c(0.0, 1.0, "C:maj"),
            c(1.0, 2.0, "C:maj!!!"),       # 非法
            c(2.0, 3.0, "hdim7"),          # 非法(缺根音)
        ])
        out = td / "bad.lab"
        try:
            convert_file(p, out, 0.0)
            check("非法標籤報錯", False, "未拋錯")
        except ConvertError as exc:
            msg = str(exc)
            check("非法標籤報錯含標籤與數量",
                  "C:maj!!!" in msg and "hdim7" in msg and "2/3" in msg, msg[:100])
        check("報錯時不寫出輸出檔", not out.exists())
        # 對照:合法但罕見的標籤(Harte 全集)應通過
        p = make_json("oklabels.json", [
            c(0.0, 1.0, "Gb:maj6"), c(1.0, 2.0, "C:sus4(b7)"),
            c(2.0, 3.0, "A:maj(*3)"), c(3.0, 4.0, "N"), c(4.0, 5.0, "F"),
        ])
        out = td / "oklabels.lab"
        try:
            convert_file(p, out, 0.0)
            load_lab(out)
            check("RWC 特有記法 + N + 純根音全數通過", True)
        except Exception as exc:  # noqa: BLE001
            check("RWC 特有記法 + N + 純根音全數通過", False, str(exc)[:80])

        # (e) <1ms 縫隙:吸附而非插 N(避免 3 位小數退化)
        print("\n(e) <1ms 縫隙吸附")
        p = make_json("tiny.json", [c(0.0, 1.0004, "C:maj"), c(1.0008, 2.0, "D:min")])
        out = td / "tiny.lab"
        stats = convert_file(p, out, 0.0)
        check("tiny gap 吸附(gaps_filled=0)", stats["gaps_filled"] == 0
              and stats["tiny_gaps_snapped"] == 1, str(stats))
        load_lab(out)
        check("吸附後輸出過 load_lab", True)

        # (f) CLI 端到端:成功路徑 + 非法標籤 exit code
        print("\n(f) CLI 端到端(subprocess)")
        import subprocess
        py = sys.executable
        script = Path(__file__).resolve()
        p = make_json("cli.json", [c(0.0, 1.0, "C:maj"), c(1.5, 2.5, "D:min")])
        out = td / "cli.lab"
        r = subprocess.run([py, str(script), str(p), "-o", str(out)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        check("CLI 成功 exit 0 且產出 .lab", r.returncode == 0 and out.is_file(),
              f"exit={r.returncode} stderr={r.stderr.strip()[:80]}")
        load_lab(out)
        check("CLI 產出過 load_lab", True)
        p = make_json("cli_bad.json", [c(0.0, 1.0, "notachord")])
        r = subprocess.run([py, str(script), str(p), "-o", str(td / "cli_bad.lab")],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        check("CLI 非法標籤 exit 1 且stderr 含標籤",
              r.returncode == 1 and "notachord" in (r.stderr or ""),
              f"exit={r.returncode}")

    print(f"\n自我測試總結:{n_pass} 過 / {n_fail} 掛")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())