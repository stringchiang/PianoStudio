"""階段 1 和弦評估評分 harness:MIREX 標準五詞彙 CSR/WCSR。

對 McGill Billboard ground truth(.lab)計算 MIREX 標準和弦指標
(chord symbol recall),內建合成自我測試(--self-test)驗證 metric 行為。
本腳本零音訊依賴:輸入只有 .lab 標注檔。

計分方法學(MIREX,見 research/stage1-billboard-eval.md §1.8):
  - 五個詞彙:root only / maj-min {N,maj,min} / sevenths {N,maj,min,maj7,min7,7}
    / maj-min+inversions / sevenths+inversions。
  - 映射規則 = 「output 的 interval 集合必須是 input 的最大子集」
    (例:GT G:7(#9) → 預測 G:maj 在 maj-min 下算對;G:7(#9) → G:7 在 sevenths 下算對)。
    本腳本的映射/計分層直接採用 mir_eval.chord 的五個比較函數
    (root/majmin/sevenths/majmin_inv/sevenths_inv)——已實測其語意與官方
    MusOOEvaluator(MIREX 計分二進位,ismir-mirex/mirex-evaluation 所呼叫)的
    「兩側型別歸約後精確比對」一致:
      * majmin 下 C:maj7 與 C:maj 互換皆算對(兩側 collapse 到三和弦核心);
      * sevenths 下 C:maj7 vs C:maj 算錯(七和弦以內精確比對);
      * C:maj9≡C:maj7、C:9≡C:7(mir_eval QUALITIES 表已把延伸和弦摺進 tetrad 核心,
        與 MusOO tetrad(false) 歸約同效)。
  - 無法映射的和弦(X 類:sus/dim/aug/:5//:1/1 等):在 GT 端 → 該區間排除計分
    (comparison = -1,不進分母);在預測端 → 算 mismatch(0 分)。
  - CSR(chord symbol recall)以合併邊界後的連續重疊時長加權;
    WCSR = 跨曲以曲長加權:Σ(CSR_i × dur_i) / Σ dur_i。
  - 分段指標:directional Hamming distance 雙方向 → OverSeg/UnderSeg/MeanSeg
    (mir_eval.chord.overseg/underseg/seg;MeanSeg = min(Over, Under))。

GT 來源(McGill Billboard chord dataset,CC0):
  J. A. Burgoyne, J. S. Wild, I. Fujinaga, ISMIR 2011(McGill Billboard chord
  annotations;本 repo 使用其 MIREX 詞彙映射版 .lab)。
  - mirex 詞彙 tar:
    https://www.dropbox.com/s/fg8lvy79o7etiyc/billboard-2.0.1-mirex.tar.gz?dl=1
  - index:
    https://www.dropbox.com/s/o0olz0uwl9z9stb/billboard-2.0-index.csv?dl=1
  - 解壓至 Datasets/mcgill-billboard/<id>/(890 個 id 目錄),每曲含
    majmin.lab / majmin7.lab / majmininv.lab / majmin7inv.lab(tab 分隔,
    Harte 記法;N=無和弦、X=無法映射到目標詞彙)。
  評分段實作:mir_eval (C. Raffel et al., "mir_eval: A Transparent Implementation
  of Common MIR Metrics", ISMIR 2014)。官方 MIREX 計分器參考:
  ismir-mirex/mirex-evaluation(包 MusOOEvaluator)。

用法:
  python stage1_evaluate.py --self-test
  python stage1_evaluate.py Datasets/mcgill-billboard/0003/majmin.lab --identity
      # 以 GT 原樣當預測(自我一致性檢查;五詞彙應全 100%)
  python stage1_evaluate.py Datasets/mcgill-billboard/0003/majmin.lab \\
      Datasets/mcgill-billboard/0003/majmin7.lab ... --pred results/song.lab
      # 系統輸出 vs Billboard GT(詞彙由 GT 檔名推斷)
  python stage1_evaluate.py "Datasets/mcgill-billboard/*/majmin.lab" --pred p.lab
      # PowerShell 不展開 wildcard;本腳本內部展開(含目錄輸入)

詞彙由 GT 檔名推斷:majmin→maj-min(+root)、majmin7→sevenths、
majmininv→maj-min+inv、majmin7inv→sevenths+inv;root 分數由 majmin.lab
(缺時 majmin7.lab)計算。--identity 模式對每個檔跑全部五詞彙。

輸入驗證:.lab 壞行(欄位數/非數字/時間倒流/縫隙或重疊)、無法解析的標籤、
詞彙外的 GT 標籤 → 明確錯誤(檔名:行號),不吞例外。
--lenient-gt 可將「詞彙外 GT 標籤」降為警告並照 MIREX 規則排除計分
(供未来全詞彙 GT,如 RWC .lab 使用)。

注意:v1 不做「階段 0 系統輸出 vs Billboard GT」配對(測試曲與 Billboard
為不同歌曲);配對評估等音檔取得後才做(v1 預測來源 = --identity 或
--self-test 的合成擾動)。
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import warnings
from collections import OrderedDict
from pathlib import Path

import numpy as np

import mir_eval.chord
import mir_eval.util

__version__ = "0.1.0"

# ---------------------------------------------------------------------------
# 詞彙定義
# ---------------------------------------------------------------------------
# compare: mir_eval.chord 的五個 MIREX 比較函數(語意已對照官方 MusOOEvaluator)
# gt_file: 對應的 McGill MIREX 詞彙檔名(stem,不含 .lab)
VOCABULARIES: "OrderedDict[str, dict]" = OrderedDict(
    [
        ("root", {"compare": mir_eval.chord.root, "gt_file": None,
                  "desc": "root only"}),
        ("majmin", {"compare": mir_eval.chord.majmin, "gt_file": "majmin",
                    "desc": "maj-min {N,maj,min}"}),
        ("sevenths", {"compare": mir_eval.chord.sevenths, "gt_file": "majmin7",
                      "desc": "sevenths {N,maj,min,maj7,min7,7}"}),
        ("majmin_inv", {"compare": mir_eval.chord.majmin_inv, "gt_file": "majmininv",
                        "desc": "maj-min + inversions"}),
        ("sevenths_inv", {"compare": mir_eval.chord.sevenths_inv, "gt_file": "majmin7inv",
                          "desc": "sevenths + inversions"}),
    ]
)

# GT 檔名 stem → 詞彙名
STEM_TO_VOCAB = {
    "majmin": "majmin",
    "majmin7": "sevenths",
    "majmininv": "majmin_inv",
    "majmin7inv": "sevenths_inv",
}

DEFAULT_DATASET = Path(__file__).resolve().parent / "Datasets" / "mcgill-billboard"


class LabFormatError(Exception):
    """.lab 檔格式錯誤(帶檔名:行號)。"""


class GtVocabularyError(Exception):
    """GT 标签超出声明词彙(带档名:行号)。"""


# ---------------------------------------------------------------------------
# .lab 解析(相容 tab 與空白分隔;壞行/縫隙/重疊/非法標籤 → 明確錯誤)
# ---------------------------------------------------------------------------
def load_lab(path: Path) -> tuple[np.ndarray, list]:
    """解析 .lab(start end chord,tab 或空白分隔,秒)。

    驗證:三欄、start/end 為非負數字、end > start、區間相接
    (不重疊、無縫隙——mir_eval 的 merge 会让标签跨缝滲漏,故縫隙報錯)、
    標籤為合法 Harte 記法(mir_eval CHORD_RE)。
    """
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise LabFormatError(f"無法讀取檔案 {path}:{exc}") from exc

    intervals: list = []
    labels: list = []
    prev_end = None
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        fields = line.split()  # 同時相容 tab 與空白
        if len(fields) != 3:
            raise LabFormatError(
                f"{path}:{lineno}: 需要 3 欄(start end chord),實際 {len(fields)} 欄:"
                f" {raw!r}"
            )
        try:
            start = float(fields[0])
            end = float(fields[1])
        except ValueError as exc:
            raise LabFormatError(
                f"{path}:{lineno}: start/end 必須為數字:{raw!r}"
            ) from exc
        if not (np.isfinite(start) and np.isfinite(end)):
            raise LabFormatError(
                f"{path}:{lineno}: start/end 必須為有限數值:{raw!r}"
            )
        if start < 0.0:
            raise LabFormatError(f"{path}:{lineno}: start 不可為負:{raw!r}")
        if end <= start:
            raise LabFormatError(f"{path}:{lineno}: end 必須大於 start:{raw!r}")
        if prev_end is not None:
            if start < prev_end - 1e-6:
                raise LabFormatError(
                    f"{path}:{lineno}: 區間重疊(上一段 end={prev_end:.6f} > "
                    f"start={start:.6f}):{raw!r}"
                )
            if start > prev_end + 1e-6:
                raise LabFormatError(
                    f"{path}:{lineno}: 區間有縫隙(end={prev_end:.6f} < "
                    f"start={start:.6f});标签會跨缝滲漏,故拒绝:{raw!r}"
                )
            # 正規化:McGill .lab 邊界有 ~1e-12s 浮點噪聲;统一以 prev_end 為準,
            # 避免下游 directional_hamming_distance 的嚴格不相接檢查炸掉
            start = prev_end
            if end <= start:
                raise LabFormatError(
                    f"{path}:{lineno}: 區間退化(end <= start):{raw!r}"
                )
        label = fields[2]
        try:
            mir_eval.chord.validate_chord_label(label)
        except mir_eval.chord.InvalidChordException as exc:
            raise LabFormatError(
                f"{path}:{lineno}: 非法和弦標籤 {label!r}({exc})"
            ) from exc
        intervals.append([start, end])
        labels.append(label)
        prev_end = end

    if not intervals:
        raise LabFormatError(f"{path}: 沒有有效的標注行")
    return np.asarray(intervals, dtype=float), labels


# ---------------------------------------------------------------------------
# GT 詞彙驗證
# ---------------------------------------------------------------------------
def validate_gt_labels(
    path: Path, labels: list, vocabulary: str, lenient: bool = False
) -> list:
    """檢查 GT 標籤是否落在詞彙內(N/X 恒允許:X 本來就排除計分)。

    回傳詞彙外標籤的 (index, label) 清單;strict 模式下非空即拋錯。
    判定方式:用该词彙的比較函數做 self-compare——分數 >= 0 表示
    該標籤在此詞彙下可計分(mir_eval/MusOO 語意),< 0 表示詞彙外。
    """
    compare = VOCABULARIES[vocabulary]["compare"]
    bad = []
    for i, label in enumerate(labels):
        if label in ("N", "X"):
            continue
        try:
            score = float(compare([label], [label])[0])
        except mir_eval.chord.InvalidChordException:
            continue  # load_lab 已驗證過可解析性
        if score < 0:
            bad.append((i, label))
    if bad:
        examples = ", ".join(f"{lab}(行{i + 1})" for i, lab in bad[:5])
        msg = (
            f"{path}: {len(bad)} 個 GT 標籤不在 {vocabulary} 詞彙內,例:"
            f"{examples}。請確認 GT 檔與詞彙匹配(或加 --lenient-gt 改为"
            f"排除計分)"
        )
        if not lenient:
            raise GtVocabularyError(msg)
        print(f"警告:{msg}", file=sys.stderr)
    return bad


# ---------------------------------------------------------------------------
# 計分核心
# ---------------------------------------------------------------------------
def score_vocabulary(
    gt_intervals: np.ndarray,
    gt_labels: list,
    pred_intervals: np.ndarray,
    pred_labels: list,
    vocabulary: str,
) -> dict:
    """單一詞彙的 CSR 計分(mir_eval 標準配方 + MIREX X 排除)。

    步驟(與 mir_eval.chord.evaluate 一致):
      1. 預測區間裁剪/補丁對齊 GT 範圍(補 N);
      2. 合併兩側邊界;
      3. 逐合併區間做詞彙比較(-1 = GT 詞彙外 → 排除);
      4. weighted_accuracy:以時長加權,-1 區間不進分母(MIREX X 排除)。
    """
    compare = VOCABULARIES[vocabulary]["compare"]

    pred_ivs, pred_labs = mir_eval.util.adjust_intervals(
        pred_intervals, pred_labels,
        gt_intervals.min(), gt_intervals.max(),
        mir_eval.chord.NO_CHORD, mir_eval.chord.NO_CHORD,
    )
    intervals, ref_labs, est_labs = mir_eval.util.merge_labeled_intervals(
        gt_intervals, gt_labels, pred_ivs, pred_labs
    )
    durations = mir_eval.util.intervals_to_durations(intervals)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # 空/全排除時 mir_eval 的 warning 另行處理
        comparisons = compare(ref_labs, est_labs)
        comparisons = np.asarray(comparisons, dtype=float)

    # Local contract (H-01): predicted 'X' against GT 'N' (or non-'X' GT) in root must be mismatch (0.0), not 1.0
    if vocabulary == "root":
        for i, (r_lab, e_lab) in enumerate(zip(ref_labs, est_labs)):
            if e_lab == "X" and r_lab != "X" and comparisons[i] >= 0:
                comparisons[i] = 0.0

    scorable_mask = comparisons >= 0
    scorable = float(durations[scorable_mask].sum())
    excluded = float(durations[~scorable_mask].sum())
    total = float(gt_intervals.max() - gt_intervals.min())

    if scorable <= 0:
        csr = None  # 全數排除 → 分數無定義
    else:
        csr = float(
            (comparisons[scorable_mask] * durations[scorable_mask]).sum() / scorable
        )

    return {
        "vocabulary": vocabulary,
        "csr": csr,
        "scorable_s": scorable,
        "excluded_s": excluded,
        "total_s": total,
        "comparisons": comparisons,
        "durations": durations,
    }


def score_segmentation(
    gt_intervals: np.ndarray,
    gt_labels: list,
    pred_intervals: np.ndarray,
    pred_labels: list,
) -> dict:
    """分段指標:OverSeg / UnderSeg / MeanSeg(與詞彙無關,每檔算一次)。"""
    pred_ivs, pred_labs = mir_eval.util.adjust_intervals(
        pred_intervals, pred_labels,
        gt_intervals.min(), gt_intervals.max(),
        mir_eval.chord.NO_CHORD, mir_eval.chord.NO_CHORD,
    )
    ref_merged = mir_eval.chord.merge_chord_intervals(gt_intervals, gt_labels)
    est_merged = mir_eval.chord.merge_chord_intervals(pred_ivs, pred_labs)
    over = float(mir_eval.chord.overseg(ref_merged, est_merged))
    under = float(mir_eval.chord.underseg(ref_merged, est_merged))
    return {"over_seg": over, "under_seg": under, "mean_seg": min(over, under)}


def evaluate_lab_file(
    gt_path: Path,
    vocabulary: str,
    pred_path: Path | None,
    lenient_gt: bool = False,
) -> dict:
    """評估單一 (GT, 詞彙[, 預測]) 組合;pred_path=None 時以 GT 自身為預測。"""
    gt_ivs, gt_labels = load_lab(gt_path)
    validate_gt_labels(gt_path, gt_labels, vocabulary, lenient=lenient_gt)

    if pred_path is None:
        pred_ivs, pred_labels = gt_ivs, gt_labels
    else:
        pred_ivs, pred_labels = load_lab(pred_path)

    res = score_vocabulary(gt_ivs, gt_labels, pred_ivs, pred_labels, vocabulary)
    res["segmentation"] = score_segmentation(
        gt_ivs, gt_labels, pred_ivs, pred_labels
    )
    res["gt"] = str(gt_path)
    res["pred"] = str(pred_path) if pred_path else None
    res["n_gt_segments"] = len(gt_labels)
    res["gt_duration_s"] = float(gt_ivs.max() - gt_ivs.min())
    return res


# ---------------------------------------------------------------------------
# WCSR 聚合
# ---------------------------------------------------------------------------
def aggregate_wcsr(results: list) -> "dict[str, float | None]":
    """跨曲 WCSR = Σ(CSR_i × dur_i) / Σ dur_i(只累計有分數的曲)。"""
    by_vocab: "dict[str, list]" = {}
    for res in results:
        by_vocab.setdefault(res["vocabulary"], []).append(res)
    out = {}
    for vocab, rows in by_vocab.items():
        num = den = 0.0
        for res in rows:
            if res["csr"] is None:
                continue
            num += res["csr"] * res["gt_duration_s"]
            den += res["gt_duration_s"]
        out[vocab] = (num / den) if den > 0 else None
    return out


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def expand_inputs(paths: list) -> list:
    """展開輸入:單檔、目錄(取 *.lab)、含 wildcard 的路徑(PowerShell 不展開)。"""
    out: list = []
    for p in paths:
        p = Path(p)
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            out.extend(sorted(p.glob("*.lab")))
        elif any(ch in str(p) for ch in "*?["):
            # wildcard 可能在路徑中段(如 Datasets/mcgill-billboard/*/majmin.lab);
            # pathlib.glob 不支援絕對路徑 pattern,改用 glob 模組
            import glob as glob_mod
            matches = sorted(Path(q) for q in glob_mod.glob(str(p)) if Path(q).is_file())
            if matches:
                out.extend(matches)
            else:
                out.append(p)  # 留給呼叫端報錯
        else:
            out.append(p)
    return out


def infer_vocabulary(gt_path: Path) -> str:
    vocab = STEM_TO_VOCAB.get(gt_path.stem)
    if vocab is None:
        raise LabFormatError(
            f"{gt_path}: 無法由檔名推斷詞彙;支援的 GT 檔名:"
            f"{', '.join(STEM_TO_VOCAB)}(.lab)"
        )
    return vocab


def fmt_pct(x) -> str:
    return "n/a" if x is None else f"{x * 100:.2f}%"


def print_score_table(results: list, mode: str, pred_path: Path | None) -> None:
    """輸出分數表:每列 = (檔案, 詞彙) × CSR/WCSR + 可計分/排除時長。

    WCSR 欄 = 該曲對所屬詞彙 corpus WCSR 的貢獻(CSR × dur / Σ dur of 同詞彙各曲)。
    """
    wcsr = aggregate_wcsr(results)
    den_by_vocab: dict = {}
    for res in results:
        if res["csr"] is not None:
            den_by_vocab[res["vocabulary"]] = (
                den_by_vocab.get(res["vocabulary"], 0.0) + res["gt_duration_s"]
            )

    print(f"\n模式:{mode}" + (f"|預測:{pred_path}" if pred_path else "|預測:GT 自身"))
    print(f"{'檔案':<52} {'詞彙':<14} {'CSR':>9} {'WCSR':>9} "
          f"{'可計分':>9} {'排除X':>8}")
    print("─" * 106)
    for res in results:
        name = Path(res["gt"]).name
        parent = Path(res["gt"]).parent.name
        label = f"{parent}/{name}" if parent else name
        den = den_by_vocab[res["vocabulary"]]
        w = (
            (res["csr"] * res["gt_duration_s"] / den)
            if (res["csr"] is not None and den > 0)
            else None
        )
        print(f"{label:<52} {res['vocabulary']:<14} {fmt_pct(res['csr']):>9} "
              f"{fmt_pct(w):>9} {res['scorable_s']:>8.1f}s {res['excluded_s']:>7.1f}s")
        seg = res["segmentation"]
        print(f"{'':<52} {'(分段)':<14} MeanSeg={fmt_pct(seg['mean_seg'])} "
              f"OverSeg={fmt_pct(seg['over_seg'])} UnderSeg={fmt_pct(seg['under_seg'])}")
    print("─" * 106)
    print("WCSR(曲長加權):" + "  ".join(
        f"{v}={fmt_pct(wcsr[v])}" for v in VOCABULARIES if v in wcsr
    ))


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="階段 1 和弦評估評分 harness(MIREX 五詞彙 CSR/WCSR)",
    )
    parser.add_argument("gt", nargs="*", type=Path,
                        help="GT .lab 檔(可多檔/目錄/wildcard;詞彙由檔名推斷)")
    parser.add_argument("--pred", type=Path, default=None,
                        help="預測 .lab(Harte 記法,可含詞彙外標籤→算 mismatch)")
    parser.add_argument("--identity", action="store_true",
                        help="以 GT 自身為預測,對每檔跑全部五詞彙(自我一致性檢查)")
    parser.add_argument("--lenient-gt", action="store_true",
                        help="詞彙外 GT 標籤降為警告並排除計分(全詞彙 GT 用)")
    parser.add_argument("--json", type=Path, default=None,
                        help="另輸出 JSON 結果檔")
    parser.add_argument("--self-test", action="store_true",
                        help="執行合成自我測試(對真實 majmin.lab 加擾動驗證 metric)")
    args = parser.parse_args(argv)

    if args.self_test:
        return run_self_test()

    if args.pred is not None and args.identity:
        print("錯誤:--pred 與 --identity 互斥", file=sys.stderr)
        return 2
    if not args.gt:
        parser.error("需要至少一個 GT .lab(或改用 --self-test)")

    gt_files = expand_inputs(args.gt)
    for p in gt_files:
        if not p.is_file():
            print(f"錯誤:找不到檔案 {p}", file=sys.stderr)
            return 2

    results: list = []
    try:
        for gt_path in gt_files:
            if args.identity:
                # 自我一致性檢查:GT 自身當預測,五詞彙都跑
                # (跨詞彙時不做 strict 驗證:mir_eval 對詞彙外標籤原生排除)
                gt_ivs, gt_labels = load_lab(gt_path)
                for vocab in VOCABULARIES:
                    res = score_vocabulary(gt_ivs, gt_labels, gt_ivs, gt_labels, vocab)
                    res["segmentation"] = score_segmentation(
                        gt_ivs, gt_labels, gt_ivs, gt_labels
                    )
                    res["gt"] = str(gt_path)
                    res["pred"] = None
                    res["n_gt_segments"] = len(gt_labels)
                    res["gt_duration_s"] = float(gt_ivs.max() - gt_ivs.min())
                    results.append(res)
            else:
                vocab = infer_vocabulary(gt_path)
                results.append(evaluate_lab_file(gt_path, vocab, args.pred,
                                                 args.lenient_gt))
                # root 分數:每個 GT 所在目錄(曲目)由 majmin.lab(缺時 majmin7.lab)各計算一次
                gt_parent = gt_path.resolve().parent
                if vocab in ("majmin", "sevenths") and not any(
                    r["vocabulary"] == "root" and Path(r["gt"]).resolve().parent == gt_parent
                    for r in results
                ):
                    results.append(
                        evaluate_lab_file(gt_path, "root", args.pred, args.lenient_gt)
                    )
    except (LabFormatError, GtVocabularyError) as exc:
        print(f"錯誤:{exc}", file=sys.stderr)
        return 2

    if not args.identity and not any(r["vocabulary"] == "root" for r in results):
        print("提示:root 分數需要 majmin.lab 或 majmin7.lab;未提供,已跳过",
              file=sys.stderr)

    # root 列排前面(与 VOCABULARIES 顺序一致)
    results.sort(key=lambda r: (list(VOCABULARIES).index(r["vocabulary"]), r["gt"]))

    print_score_table(results, "identity" if args.identity else "pred", args.pred)

    if args.json is not None:
        uniq_dur = {}
        for res in results:
            uniq_dur[res["gt"]] = res["gt_duration_s"]
        payload = {
            "tool": "stage1_evaluate",
            "version": __version__,
            "mode": "identity" if args.identity else "pred",
            "pred": str(args.pred) if args.pred else None,
            "files": [
                {k: v for k, v in res.items()
                 if k not in ("comparisons", "durations")}
                for res in results
            ],
            "corpus": {
                "n_files": len(uniq_dur),
                "total_duration_s": sum(uniq_dur.values()),
                "wcsr": aggregate_wcsr(results),
            },
        }
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        print(f"JSON → {args.json}")
    return 0


# ---------------------------------------------------------------------------
# 自我測試(--self-test)
# ---------------------------------------------------------------------------
SELF_TEST_SEED = 20261222


def _pick_self_test_song(dataset: Path) -> Path:
    """確定性挑選自我測試用曲:事件多、且 N/X/maj 皆有一定數量。"""
    if not dataset.is_dir():
        raise LabFormatError(
            f"找不到 GT 資料集目錄 {dataset};請先下載 McGill Billboard mirex tar "
            f"(見本腳本 docstring)並解壓到 Datasets/mcgill-billboard/"
        )
    best = None
    for d in sorted(p for p in dataset.iterdir() if p.is_dir()):
        p = d / "majmin.lab"
        if not p.is_file():
            continue
        ivs, labels = load_lab(p)
        n_x = sum(1 for x in labels if x == "X")
        n_n = sum(1 for x in labels if x == "N")
        n_maj = sum(1 for x in labels if x.endswith(":maj"))
        n_min = sum(1 for x in labels if x.endswith(":min"))
        score = min(n_x, n_n, n_maj, n_min)
        if len(labels) >= 30 and score >= 5:
            best = p
            break
    if best is None:
        raise LabFormatError(f"{dataset}: 找不到適合自我測試的 majmin.lab(事件數不足)")
    return best


def _jitter_boundaries(intervals: np.ndarray, rng) -> np.ndarray:
    """邊界隨機平移 ±0.3s(相鄰區間內保留 0.05s 餘裕;標籤不動)。"""
    ivs = intervals.copy()
    n = len(ivs)
    for i in range(1, n):  # 内部邊界:边界 i = ivs[i-1] 的 end = ivs[i] 的 start
        lo = ivs[i - 1, 0] + 0.05
        hi = ivs[i, 1] - 0.05
        if hi <= lo:
            continue  # 區間太短,不抖
        delta = rng.uniform(-0.3, 0.3)
        new_b = min(max(ivs[i, 0] + delta, lo), hi)
        ivs[i - 1, 1] = new_b  # 兩側同步平移,維持相接
        ivs[i, 0] = new_b
    return ivs


def _flip_maj_to_min(labels: list, rng, p: float = 0.4) -> list:
    """隨機把 maj 標籤翻成 min(翻轉比例由 _flipped_fraction 按時長計算)。"""
    new = list(labels)
    for i, lab in enumerate(new):
        if lab.endswith(":maj") and rng.random() < p:
            new[i] = lab[: -len(":maj")] + ":min"
    return new


def _flipped_fraction(intervals: np.ndarray, orig: list, flipped: list) -> float:
    """翻轉段時長 / 可計分(非 X)時長。"""
    flipped_t = sum(
        e - s for (s, e), a, b in zip(intervals, orig, flipped) if a != b
    )
    scorable_t = sum(e - s for (s, e), x in zip(intervals, orig) if x != "X")
    return flipped_t / scorable_t if scorable_t > 0 else 0.0


def run_self_test() -> int:
    """合成自我測試:對真實 majmin.lab 生成擾動預測,驗證 metric 行為。

    (a) GT 原樣複製 → 五詞彙 100%
    (b) 邊界平移 ±0.3s → 重疊/分段分數下降;root 與 majmin 同步下降
        (邊界損失與品質無關;「root 大致不變」相對於 majmin 成立——
         root 真正『不變』的場景是 (c) 品質翻轉)
    (c) maj→min 翻轉 → root 仍 100%,majmin 按扰动比例下降
    (d) 不可映射和弦(C:sus4/C:5)→ GT 端排除、預測端 mismatch
    (e) N 區間 → N 處理正確(N==N 算對;N vs 和弦算錯)
    (f) WCSR 聚合數學(合成兩曲)
    (g) 輸入驗證:壞行/非法標籤/縫隙 → 明確錯誤
    """
    rng = np.random.default_rng(SELF_TEST_SEED)
    n_pass = n_fail = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal n_pass, n_fail
        status = "PASS" if ok else "FAIL"
        if ok:
            n_pass += 1
        else:
            n_fail += 1
        print(f"  [{status}] {name}" + (f" — {detail}" if detail else ""))

    song = _pick_self_test_song(DEFAULT_DATASET)
    print(f"自我測試(seed={SELF_TEST_SEED}):GT={song}")
    gt_ivs, gt_labels = load_lab(song)

    # ---------- (a) GT 原樣複製 ----------
    print("\n(a) GT 原樣複製 → 五詞彙 100%")
    for vocab in VOCABULARIES:
        res = score_vocabulary(gt_ivs, gt_labels, gt_ivs, gt_labels, vocab)
        seg = score_segmentation(gt_ivs, gt_labels, gt_ivs, gt_labels)
        check(f"{vocab} CSR=100%", res["csr"] is not None and abs(res["csr"] - 1.0) < 1e-9,
              f"CSR={fmt_pct(res['csr'])}, 排除X={res['excluded_s']:.1f}s")
        check(f"{vocab} MeanSeg=100%", abs(seg["mean_seg"] - 1.0) < 1e-9,
              f"MeanSeg={fmt_pct(seg['mean_seg'])}")

    # ---------- (b) 邊界平移 ----------
    print("\n(b) 邊界隨機平移 ±0.3s → 重疊/分段下降,root 與 majmin 同步")
    jit_ivs = _jitter_boundaries(gt_ivs, rng)
    clean = {v: score_vocabulary(gt_ivs, gt_labels, gt_ivs, gt_labels, v)["csr"]
             for v in VOCABULARIES}
    jit = {v: score_vocabulary(gt_ivs, gt_labels, jit_ivs, gt_labels, v)["csr"]
           for v in VOCABULARIES}
    seg_jit = score_segmentation(gt_ivs, gt_labels, jit_ivs, gt_labels)
    n_moved = int((np.abs(jit_ivs[:, 0] - gt_ivs[:, 0]) > 1e-9).sum())
    print(f"  (移動了 {n_moved} 個邊界)")
    for vocab in VOCABULARIES:
        check(f"{vocab} CSR 下降", jit[vocab] < clean[vocab] - 1e-6,
              f"{fmt_pct(clean[vocab])} → {fmt_pct(jit[vocab])}")
    check("MeanSeg 下降", seg_jit["mean_seg"] < 0.999,
          f"MeanSeg={fmt_pct(seg_jit['mean_seg'])}")
    check("root 與 majmin 同步下降(差異 ≤0.05)",
          abs(jit["root"] - jit["majmin"]) <= 0.05 and jit["root"] >= jit["majmin"],
          f"root={fmt_pct(jit['root'])}, majmin={fmt_pct(jit['majmin'])}")

    # ---------- (c) maj→min 翻轉 ----------
    print("\n(c) 隨機 maj→min 翻轉 → root 不变,majmin 按比例下降")
    flipped_labels = _flip_maj_to_min(gt_labels, rng, p=0.4)
    frac = _flipped_fraction(gt_ivs, gt_labels, flipped_labels)
    r_root = score_vocabulary(gt_ivs, gt_labels, gt_ivs, flipped_labels, "root")
    r_mm = score_vocabulary(gt_ivs, gt_labels, gt_ivs, flipped_labels, "majmin")
    check("root CSR 仍 100%", r_root["csr"] is not None and abs(r_root["csr"] - 1.0) < 1e-9,
          f"CSR={fmt_pct(r_root['csr'])}")
    expected = 1.0 - frac
    check("majmin CSR ≈ 1 − 翻轉比例",
          r_mm["csr"] is not None and abs(r_mm["csr"] - expected) <= 0.005,
          f"CSR={fmt_pct(r_mm['csr'])}, 預期={fmt_pct(expected)}(翻轉了 {frac * 100:.1f}% 可計分時長)")

    # ---------- (d) 不可映射和弦 ----------
    print("\n(d) 不可映射和弦(C:sus4 / C:5)→ GT 端排除、預測端 mismatch")
    d_ivs = np.array([[0.0, 1.0], [1.0, 2.0], [2.0, 3.0], [3.0, 4.0]])
    d_gt = ["C:maj", "C:sus4", "C:5", "D:maj"]
    # GT 端:C:sus4/C:5 → 排除(不進分母);可計分 2s 全對 → 100%
    r = score_vocabulary(d_ivs, d_gt, d_ivs, d_gt, "majmin")
    check("GT 端不可映射 → 排除計分(CSR=100%,排除 2s)",
          r["csr"] is not None and abs(r["csr"] - 1.0) < 1e-9
          and abs(r["excluded_s"] - 2.0) < 1e-9,
          f"CSR={fmt_pct(r['csr'])}, 排除={r['excluded_s']:.1f}s")
    # 對照:若排除機制壞掉(-1 當 0 分進分母),同一組數據 CSR 會變成 50%
    comps0 = np.where(r["comparisons"] < 0, 0.0, r["comparisons"])
    csr_broken = float((comps0 * r["durations"]).sum() / r["durations"].sum())
    check("對照:排除失效(-1 當 0)時 CSR=50% → 證明 100% 來自排除機制",
          abs(csr_broken - 0.5) < 1e-9, f"csr_broken={fmt_pct(csr_broken)}")
    # 預測端:C:sus4 在預測 → majmin mismatch(0);但 root 詞彙下根音正確 → 100%
    d2_ivs = np.array([[0.0, 1.0], [1.0, 2.0]])
    d2_gt = ["C:maj", "D:maj"]
    d2_pred = ["C:sus4", "D:maj"]
    r_mm = score_vocabulary(d2_ivs, d2_gt, d2_ivs, d2_pred, "majmin")
    check("預測端 C:sus4 → majmin mismatch(50%)",
          r_mm["csr"] is not None and abs(r_mm["csr"] - 0.5) < 1e-9,
          f"CSR={fmt_pct(r_mm['csr'])}")
    r_root = score_vocabulary(d2_ivs, d2_gt, d2_ivs, d2_pred, "root")
    check("預測端 C:sus4 在 root 詞彙下根音正確(100%)",
          r_root["csr"] is not None and abs(r_root["csr"] - 1.0) < 1e-9,
          f"CSR={fmt_pct(r_root['csr'])}")
    r5 = score_vocabulary(d2_ivs, d2_gt, d2_ivs, ["C:5", "D:maj"], "majmin")
    check("預測端 C:5 → majmin mismatch(50%)",
          r5["csr"] is not None and abs(r5["csr"] - 0.5) < 1e-9,
          f"CSR={fmt_pct(r5['csr'])}")
    # GT 端 literal X 與不可映射排除等價
    x_gt = ["C:maj", "X", "C:5", "D:maj"]
    r_x = score_vocabulary(d_ivs, x_gt, d_ivs, x_gt, "majmin")
    check("GT 端 X 標籤 → 排除計分",
          r_x["csr"] is not None and abs(r_x["csr"] - 1.0) < 1e-9
          and abs(r_x["excluded_s"] - 2.0) < 1e-9,
          f"CSR={fmt_pct(r_x['csr'])}, 排除={r_x['excluded_s']:.1f}s")

    # ---------- (e) N 區間 ----------
    print("\n(e) N 區間處理")
    e_ivs = np.array([[0.0, 1.0], [1.0, 2.0], [2.0, 3.0]])
    e_gt = ["C:maj", "N", "D:maj"]
    r = score_vocabulary(e_ivs, e_gt, e_ivs, e_gt, "majmin")
    check("N==N 算對(100%)", r["csr"] is not None and abs(r["csr"] - 1.0) < 1e-9,
          f"CSR={fmt_pct(r['csr'])}")
    e_pred_n = ["C:maj", "C:maj", "D:maj"]  # GT N → 預測和弦 → mismatch
    r = score_vocabulary(e_ivs, e_gt, e_ivs, e_pred_n, "majmin")
    check("GT N vs 預測和弦 → mismatch(66.7%)",
          r["csr"] is not None and abs(r["csr"] - 2.0 / 3.0) < 1e-9,
          f"CSR={fmt_pct(r['csr'])}")
    e_pred_n2 = ["C:maj", "N", "N"]  # 預測 N vs GT D:maj → mismatch
    r = score_vocabulary(e_ivs, e_gt, e_ivs, e_pred_n2, "majmin")
    check("GT 和弦 vs 預測 N → mismatch(66.7%)",
          r["csr"] is not None and abs(r["csr"] - 2.0 / 3.0) < 1e-9,
          f"CSR={fmt_pct(r['csr'])}")
    r = score_vocabulary(e_ivs, e_gt, e_ivs, e_pred_n2, "root")
    check("root 詞彙下 N vs 和弦同样 mismatch(66.7%)",
          r["csr"] is not None and abs(r["csr"] - 2.0 / 3.0) < 1e-9,
          f"CSR={fmt_pct(r['csr'])}")

    # ---------- (f) WCSR 聚合 ----------
    print("\n(f) WCSR 聚合(合成兩曲:10s 全對 + 10s 半錯)")
    f_ivs = np.array([[0.0, 5.0], [5.0, 10.0]])
    f_gt = ["C:maj", "D:maj"]
    song_a = score_vocabulary(f_ivs, f_gt, f_ivs, f_gt, "majmin")
    song_b = score_vocabulary(f_ivs, f_gt, f_ivs, ["C:maj", "N"], "majmin")
    song_a["gt_duration_s"], song_b["gt_duration_s"] = 10.0, 10.0
    w = aggregate_wcsr([song_a, song_b])
    check("WCSR = (1.0×10 + 0.5×10) / 20 = 0.75",
          w["majmin"] is not None and abs(w["majmin"] - 0.75) < 1e-9,
          f"WCSR={fmt_pct(w['majmin'])}")

    # ---------- (g) 輸入驗證 ----------
    print("\n(g) 輸入驗證:壞行/非法標籤/縫隙 → 明確錯誤")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        cases = [
            ("bad_fields.lab", "0.0 1.0 C:maj\n1.0 2.0\n", "3 欄"),
            ("bad_time.lab", "0.0 1.0 C:maj\n2.0 1.5 N\n", "end 必須大於 start"),
            ("bad_label.lab", "0.0 1.0 hello\n", "非法和弦標籤"),
            ("gap.lab", "0.0 1.0 C:maj\n2.0 3.0 N\n", "縫隙"),
            ("overlap.lab", "0.0 2.0 C:maj\n1.0 3.0 N\n", "重疊"),
        ]
        for fname, content, expect in cases:
            p = td / fname
            p.write_text(content, encoding="utf-8")
            try:
                load_lab(p)
                check(f"{fname} 报错", False, "未拋出錯誤")
            except LabFormatError as exc:
                check(f"{fname} 报错含『{expect}』", expect in str(exc), str(exc))
        # 詞彙外 GT 標籤:strict 報錯 / lenient 降為警告
        p = td / "oov.lab"
        p.write_text("0.0 1.0 C:maj\n1.0 2.0 C:sus4\n", encoding="utf-8")
        ivs, labs = load_lab(p)
        try:
            validate_gt_labels(p, labs, "majmin", lenient=False)
            check("詞彙外 GT 標籤 strict 報錯", False, "未拋出錯誤")
        except GtVocabularyError as exc:
            check("詞彙外 GT 標籤 strict 報錯", "C:sus4" in str(exc), str(exc)[:80])
        bad = validate_gt_labels(p, labs, "majmin", lenient=True)
        check("詞彙外 GT 標籤 lenient 降為警告", len(bad) == 1, f"bad={bad}")

    # ---------- 總結 ----------
    print(f"\n自我測試總結:{n_pass} 過 / {n_fail} 掛")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    # Windows 主控台/管預設 cp950,中文與特殊符號會編碼失敗;強制 UTF-8
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())