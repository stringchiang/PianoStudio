"""RWC-Pop GT 掃描 + MIREX↔RWC 官方標注對應驗證(階段 1 RWC 回路前置)。

唯讀工具:不改任何 GT/harness 檔案。詞彙統計直接重用 stage1_evaluate.py 的
load_lab(harness 官方 .lab 解析器)與五詞彙 compare 函數,
確保統計口徑與計分口徑一致(詞彙外判定 = harness validate_gt_labels 同法:
N/X 恒允許,其余以 compare([L],[L]) < 0 判定)。

用法:
    python tools/scan_rwc_gt.py                    # 全掃描 + 對應驗證
    python tools/scan_rwc_gt.py --skip-verify      # 只掃描,不做 CSV 對應驗證
    python tools/scan_rwc_gt.py --gt-dir PATH --csv-dir PATH

輸出四節(確定性:固定排序、無時間戳/隨機數;重跑位元組級一致):
    [1] 盤點        檔案數、harness load_lab 相容性、總時長/事件數、每曲範圍
    [2] 詞彙統計    每詞彙 events/unique labels/詞彙外(排除)事件數與率、
                    時長與率、詞彙外標籤明細(按時長排序)
    [3] 標籤 Top20  全 GT unique 標籤前 20(按事件數)
    [4] 對應驗證    N###-M##-T##.lab ↔ RWC_P###.csv 逐曲標準化後逐值比對
                    (時間容差 1e-6 s;和弦字串精確比對)

Exit code: 0 = 全部 .lab 通過 harness 解析且所有對應組吻合;1 = 有結構性問題。
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

# Windows 主控預設 cp950,中文/特殊符號會編碼失敗;強制 UTF-8
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import stage1_evaluate as s1  # noqa: E402  harness:load_lab + VOCABULARIES(唯讀複用)

LAB_NAME_RE = re.compile(r"^N(\d{3})-M(\d+)-T(\d+)\.lab$")
TIME_TOL_S = 1e-6  # 兩來源時間皆 ≤3 位小數;1e-6 s 只吸收浮點誤差


def parse_lab_raw(path: Path) -> list[tuple[float, float, str]]:
    """原始語意解析 .lab(不做 harness 的邊界正規化):[(start, end, chord), …]。"""
    rows: list[tuple[float, float, str]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        fields = line.split()  # tab 與空白分隔皆相容
        if len(fields) != 3:
            raise ValueError(f"{path.name}: 非 3 欄:{raw!r}")
        rows.append((float(fields[0]), float(fields[1]), fields[2]))
    return rows


def parse_csv_raw(path: Path) -> list[tuple[float, float, str]]:
    """解析 rwc-annotations CSV(分號分隔;首行為 t_start;t_end;chord 表頭)。"""
    rows: list[tuple[float, float, str]] = []
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line:
            continue
        fields = [f.strip() for f in line.split(";")]
        if len(fields) != 3:
            raise ValueError(f"{path.name}: 非 3 欄:{raw!r}")
        if fields[0] == "t_start":  # 表頭列
            continue
        rows.append((float(fields[0]), float(fields[1]), fields[2]))
    return rows


def oov_map(compare, labels) -> dict[str, bool]:
    """各標籤在該詞彙下是否詞彙外(與 harness validate_gt_labels 同口徑)。"""
    cache: dict[str, bool] = {}
    for lab in labels:
        if lab in ("N", "X"):
            cache[lab] = False  # N==N 恒算對;X 本來就排除(不計為詞彙外錯誤)
            continue
        try:
            score = float(compare([lab], [lab])[0])
        except Exception:
            cache[lab] = True  # 無法比較 → 保守視為詞彙外(load_lab 已驗過可解析性,理論上不發生)
            continue
        cache[lab] = score < 0.0
    return cache


def section1_inventory(files: list[Path], parsed: dict, errors: list) -> tuple[float, int]:
    """[1] 盤點:檔案數、load_lab 相容性、總時長/事件數、每曲範圍。"""
    print("[1] 盤點")
    print(f"  .lab 檔案數:{len(files)}(目錄:{files[0].parent if files else '?'})")
    print(f"  harness load_lab 通過:{len(parsed)}/{len(files)}")
    for name, msg in errors:
        print(f"    失敗:{name} → {msg}")
    durations = {name: float(ivs.max() - ivs.min()) for name, (ivs, _) in parsed.items()}
    events = {name: len(labels) for name, (_, labels) in parsed.items()}
    total_dur = sum(durations.values())
    total_ev = sum(events.values())
    print(f"  總時長:{total_dur:.1f} s({total_dur / 3600:.2f} h);總事件數:{total_ev}")
    if durations:
        d_min = min(durations, key=durations.get)
        d_max = max(durations, key=durations.get)
        e_min = min(events, key=events.get)
        e_max = max(events, key=events.get)
        print(f"  每曲時長:min {durations[d_min]:.1f} s({d_min}) / "
              f"max {durations[d_max]:.1f} s({d_max})")
        print(f"  每曲事件數:min {events[e_min]}({e_min}) / max {events[e_max]}({e_max})")
    return total_dur, total_ev


def section2_vocabularies(parsed: dict) -> None:
    """[2] 五詞彙統計:events/unique labels/詞彙外事件數與率、時長與率、OOV 明細。"""
    print("\n[2] 詞彙統計(詞彙外 = 該詞彙 compare 自我比對 < 0 → 計分時排除,不進分母)")
    # 彙整全 corpus 的 (label → (events, duration))
    label_stats: dict[str, list] = {}  # label -> [events, dur_s]
    per_file: list[tuple[list, list]] = []
    for name in sorted(parsed):
        ivs, labels = parsed[name]
        durs = (ivs[:, 1] - ivs[:, 0]).tolist()
        per_file.append((labels, durs))
        for lab, d in zip(labels, durs):
            st = label_stats.setdefault(lab, [0, 0.0])
            st[0] += 1
            st[1] += d

    total_events = sum(st[0] for st in label_stats.values())
    total_dur = sum(st[1] for st in label_stats.values())
    unique_all = len(label_stats)
    print(f"  全 GT:events={total_events}, unique labels={unique_all}, "
          f"總時長={total_dur:.1f} s")

    header = (f"  {'詞彙':<14}{'events':>8}{'OOV_ev':>8}{'OOV_ev%':>9}"
              f"{'OOV_dur_s':>11}{'OOV_dur%':>10}{'uniq':>6}{'OOV_uniq':>9}")
    print(header)
    print("  " + "─" * (len(header) - 2))
    for vocab, spec in s1.VOCABULARIES.items():
        oov = oov_map(spec["compare"], label_stats)
        ev_oov = sum(label_stats[l][0] for l in label_stats if oov[l])
        dur_oov = sum(label_stats[l][1] for l in label_stats if oov[l])
        uniq_oov = sum(1 for l in label_stats if oov[l])
        ev_pct = (ev_oov / total_events * 100) if total_events else 0.0
        dur_pct = (dur_oov / total_dur * 100) if total_dur else 0.0
        print(f"  {vocab:<14}{total_events:>8}{ev_oov:>8}"
              f"{ev_pct:>8.2f}%"
              f"{dur_oov:>10.1f} {dur_pct:>9.2f}%"
              f"{unique_all:>6}{uniq_oov:>9}")
        # OOV 標籤明細(按時長降冪,同時長按標籤排序 → 確定性)
        oov_labels = sorted(
            ((l, label_stats[l][0], label_stats[l][1]) for l in label_stats if oov[l]),
            key=lambda t: (-t[2], t[0]),
        )
        for lab, ev, du in oov_labels[:10]:
            print(f"      OOV: {lab:<14} {ev:>5} events  {du:>8.1f} s")
        if len(oov_labels) > 10:
            print(f"      … 其余 {len(oov_labels) - 10} 個 OOV 標籤")


def section3_top_labels(parsed: dict, top_n: int) -> None:
    """[3] 全 GT unique 標籤 Top N(按事件數;同數按時長、再按標籤排序)。"""
    label_stats: dict[str, list] = {}
    for name in sorted(parsed):
        ivs, labels = parsed[name]
        durs = (ivs[:, 1] - ivs[:, 0]).tolist()
        for lab, d in zip(labels, durs):
            st = label_stats.setdefault(lab, [0, 0.0])
            st[0] += 1
            st[1] += d
    total_ev = sum(st[0] for st in label_stats.values())
    total_dur = sum(st[1] for st in label_stats.values())
    ranked = sorted(label_stats.items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[0]))
    print(f"\n[3] 全 GT unique 標籤 Top {top_n}(共 {len(label_stats)} 個)")
    print(f"  {'#':>3}  {'標籤':<16}{'events':>8}{'ev%':>8}{'dur_s':>9}{'dur%':>8}")
    for i, (lab, (ev, du)) in enumerate(ranked[:top_n], 1):
        ev_pct = (ev / total_ev * 100) if total_ev else 0.0
        dur_pct = (du / total_dur * 100) if total_dur else 0.0
        print(f"  {i:>3}  {lab:<16}{ev:>8}{ev_pct:>7.2f}%"
              f"{du:>9.1f}{dur_pct:>7.2f}%")


def section4_mapping(gt_dir: Path, csv_dir: Path) -> int:
    """[4] N###↔RWC_P### 對應驗證:逐曲標準化後逐值比對。回傳 exit code。"""
    print("\n[4] 對應驗證(N###-M##-T##.lab ↔ RWC_P###.csv;時間容差 "
          f"{TIME_TOL_S} s,和弦字元精確比對)")
    labs = sorted(gt_dir.glob("*.lab"))
    pairs: list[tuple[Path, Path | None, str]] = []  # (lab, csv|None, 原因)
    seen_csv: set[Path] = set()
    for lp in labs:
        m = LAB_NAME_RE.match(lp.name)
        if not m:
            pairs.append((lp, None, f"檔名不合 N###-M##-T##.lab 格式:{lp.name}"))
            continue
        num = int(m.group(1))
        cp = csv_dir / f"RWC_P{num:03d}.csv"
        if not cp.is_file():
            pairs.append((lp, None, f"找不到對應 CSV:{cp}"))
            continue
        pairs.append((lp, cp, ""))
        seen_csv.add(cp)

    all_csv = sorted(csv_dir.glob("RWC_P*.csv"))
    unused = [c for c in all_csv if c not in seen_csv]

    n_ok = n_bad = n_err = 0
    max_dt = 0.0
    max_dt_pair = ""
    mismatches: list[str] = []
    examples: list[str] = []
    for lp, cp, reason in pairs:
        if cp is None:
            n_err += 1
            print(f"  錯誤:{lp.name} → {reason}")
            continue
        try:
            lab_rows = parse_lab_raw(lp)
            csv_rows = parse_csv_raw(cp)
        except Exception as exc:
            n_err += 1
            print(f"  錯誤:{lp.name} ↔ {cp.name} → 解析失敗:{exc}")
            continue
        if len(lab_rows) != len(csv_rows):
            n_bad += 1
            mismatches.append(
                f"{lp.name} ↔ {cp.name}:事件數不同 lab={len(lab_rows)} csv={len(csv_rows)}"
            )
            continue
        first_diff = None
        for i, ((ls, le, lc), (cs, ce, cc)) in enumerate(zip(lab_rows, csv_rows)):
            dt = max(abs(ls - cs), abs(le - ce))
            if dt > max_dt:
                max_dt = dt
                max_dt_pair = f"{lp.name}↔{cp.name}(第{i + 1}列)"
            if dt > TIME_TOL_S or lc != cc:
                first_diff = (i + 1, (ls, le, lc), (cs, ce, cc))
                break
        if first_diff is None:
            n_ok += 1
            if len(examples) < 3:
                if lab_rows:
                    examples.append(
                        f"{lp.name} ↔ {cp.name}:{len(lab_rows)} 列全吻合"
                        f"(首列 {lab_rows[0][0]:.3f}/{lab_rows[0][1]:.3f} {lab_rows[0][2]})"
                    )
                else:
                    examples.append(f"{lp.name} ↔ {cp.name}:0 列全吻合")
        else:
            n_bad += 1
            ln, lt, ct = first_diff
            mismatches.append(
                f"{lp.name} ↔ {cp.name}:第 {ln} 列不同 lab={lt} csv={ct}"
            )

    for e in examples:
        print(f"  吻合例:{e}")
    for msg in mismatches[:5]:
        print(f"  不吻合:{msg}")
    if len(mismatches) > 5:
        print(f"  … 其余 {len(mismatches) - 5} 組不吻合")
    for c in unused:
        print(f"  警告:CSV 未被任何 .lab 對應到:{c.name}")

    print(f"  總結:配對 {len(pairs)} 組;完全吻合 {n_ok};不吻合 {n_bad};解析/對應錯誤 {n_err}")
    print(f"  全組最大時間差:{max_dt:.6f} s(出現於 {max_dt_pair or 'n/a'})")
    if unused:
        print(f"  CSV 總數 {len(all_csv)};未被使用 {len(unused)}")
    return 1 if (n_bad or n_err or unused) else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="RWC-Pop GT 掃描 + MIREX↔rwc-annotations 對應驗證(唯讀)",
    )
    parser.add_argument("--gt-dir", type=Path, default=REPO_ROOT / "Datasets" / "rwc-gt",
                        help="MIREX .lab 目錄(預設 Datasets/rwc-gt)")
    parser.add_argument("--csv-dir", type=Path, default=None,
                        help="rwc-annotations CSV 目錄(預設 <gt-dir>/rwc-csv)")
    parser.add_argument("--skip-verify", action="store_true",
                        help="跳過 [4] CSV 對應驗證")
    parser.add_argument("--top", type=int, default=20,
                        help="[3] 標籤排行榜筆數(預設 20)")
    args = parser.parse_args(argv)

    gt_dir: Path = args.gt_dir
    csv_dir: Path = args.csv_dir if args.csv_dir else gt_dir / "rwc-csv"
    if not gt_dir.is_dir():
        print(f"錯誤:找不到 GT 目錄 {gt_dir}", file=sys.stderr)
        return 2

    files = sorted(gt_dir.glob("*.lab"))
    parsed: dict[str, tuple] = {}
    errors: list[tuple[str, str]] = []
    for f in files:
        try:
            ivs, labels = s1.load_lab(f)
        except Exception as exc:  # LabFormatError 或其他
            errors.append((f.name, str(exc)))
            continue
        parsed[f.name] = (ivs, labels)

    print("=== RWC-Pop GT 掃描(harness 口徑:stage1_evaluate.load_lab + 五詞彙 compare)===")
    section1_inventory(files, parsed, errors)
    section2_vocabularies(parsed)
    section3_top_labels(parsed, args.top)

    rc = 0
    if not args.skip_verify:
        rc = section4_mapping(gt_dir, csv_dir)
    else:
        print("\n[4] 對應驗證:已跳過(--skip-verify)")

    if errors:
        rc = 1
    print(f"\nExit code:{rc}(0 = 全部解析通過且對應全吻合)")
    return rc


if __name__ == "__main__":
    sys.exit(main())
