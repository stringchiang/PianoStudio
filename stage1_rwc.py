"""階段 1 RWC-Pop 端到端評估回路 runner。

管線:音檔盤點 → GT 配對 → stage0 分析(subprocess)→ JSON→.lab 轉換
     (tools\\json2lab.py, subprocess)→ GT 四詞彙 staging → stage1_evaluate.py
     計分(subprocess,單次呼叫 4 個 GT 檔 → 五詞彙分數)→ 逐曲表 + corpus
     WCSR 聚合。

對應律(2026-12-22 全數驗證,見 research/stage1-rwc-prep.md §2):
    音檔 RWC_P### ↔ Datasets\\rwc-gt\\N###-*.lab(序號即對應;M/T 段與配對無關)

呼叫模式(實測確認,見 research/stage1-rwc-runner.md §2):
    stage1_evaluate.py 單次呼叫傳入 majmin/majmin7/majmininv/majmin7inv 四個
    staged GT 檔 + --pred + --lenient-gt → 輸出全部五詞彙分數(root 由
    majmin.lab 附帶)。故每曲 1 次呼叫(100 曲 = 100 次),不是 400 次。
    --lenient-gt 必加:RWC GT 含詞彙外標籤(majmin 7.39% / sevenths 10.11%
    時長),strict 模式直接 exit 2。

Resume:已存在且完整的 stage0 JSON / 預測 .lab / staged GT / 計分 JSON 預設
跳過;--force 全部重跑(含 stage0,昂貴)。--shift-seconds 改變時自動強制
重轉換 + 重計分(stage0 JSON 不受平移影響,仍复用;manifest 記錄使用的平移量,
見 score-dir\\pipeline_state.json)。

對齊:執行時對第一首有預測的曲做「首曲對齊檢查」(比較 stage0 前幾個和弦
vs GT 前幾列,報告偏移建議);不自动修改——用 --shift-seconds 手動修正
(平移定義:t → t − S,S>0 = 預測整體比 GT 晚)。

用法:
  python stage1_rwc.py --audio-dir Datasets\\rwc\\<解压目錄> --dry-run   # 只规划
  python stage1_rwc.py --audio-dir Datasets\\rwc\\<解压目錄>            # 完整跑
  python stage1_rwc.py --audio-dir ... --limit 1                       # 只跑第一首
  python stage1_rwc.py --audio-dir ... --shift-seconds 0.25            # 对齐修正
  python stage1_rwc.py --self-test                                     # 合成自我測試

Exit codes:0 全部成功 | 1 部分曲失敗(見摘要)| 2 設定錯誤(無音檔/無配對等)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

# line_buffering:redirect 到檔/管線時 stdout 預設块缓冲,会让进度行落在
# stderr 错误之后(顺序错乱);行缓冲保证日志顺序与终端一致
sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

__version__ = "0.1.0"

REPO_ROOT = Path(__file__).resolve().parent
PY = sys.executable
STAGE0_SCRIPT = REPO_ROOT / "stage0_analyze.py"
HARNESS_SCRIPT = REPO_ROOT / "stage1_evaluate.py"
JSON2LAB_SCRIPT = REPO_ROOT / "tools" / "json2lab.py"
DEFAULT_GT_DIR = REPO_ROOT / "Datasets" / "rwc-gt"

# harness 詞彙由 GT 檔名推斷(STEM_TO_VOCAB);staging 用這四個檔名
VOCAB_STEMS = ("majmin", "majmin7", "majmininv", "majmin7inv")
VOCAB_ORDER = ("root", "majmin", "sevenths", "majmin_inv", "sevenths_inv")

# 音檔盤點:弹性 glob(RWC_P### 任意常见音源副档名;副档名未確認,见 prep §6-Q1)
AUDIO_EXTS = {".wav", ".mp3", ".flac", ".ogg", ".oga", ".m4a", ".aac",
              ".aif", ".aiff", ".wma", ".opus"}
RE_AUDIO_STEM = re.compile(r"^rwc_p(\d{1,4})$", re.IGNORECASE)
RE_GT_NAME = re.compile(r"^n(\d{1,4})-.*\.lab$", re.IGNORECASE)

MANIFEST_NAME = "pipeline_state.json"

CALIBRATION = ("MIREX 2026 RWC-Pop MajMin(近似可比,官方 MusOOEvaluator):"
               "Chordino 77.78 / MuQ-BTC 86.65 / ChordFormer 87.70 / SLASH 89.02")


class RunnerError(Exception):
    """設定階段錯誤(無音檔、無配對、目錄不存在等)→ exit 2。"""


@dataclass
class SongPair:
    num: int                 # RWC 序號(1..100)
    song_id: str             # 正規化显示名:RWC_P###(三位數)
    audio: Path              # 音檔路径(盘點實際找到)
    gt: Path                 # Datasets\\rwc-gt\\N###-*.lab


# ---------------------------------------------------------------------------
# .lab 最小解析(對齊檢查用;不 import harness,保持 runner 依赖面最小)
# ---------------------------------------------------------------------------
def parse_lab(path: Path) -> list:
    """解析 .lab → [(start, end, label), …];壞行 → RunnerError(檔:行号)。"""
    rows = []
    for lineno, raw in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        f = line.split()
        if len(f) != 3:
            raise RunnerError(f"{path}:{lineno}: .lab 需 3 欄,實際 {len(f)} 欄:{raw!r}")
        try:
            rows.append((float(f[0]), float(f[1]), f[2]))
        except ValueError as exc:
            raise RunnerError(f"{path}:{lineno}: start/end 非數字:{raw!r}") from exc
    if not rows:
        raise RunnerError(f"{path}: 沒有有效的標注行")
    return rows


# ---------------------------------------------------------------------------
# 盤點與配對
# ---------------------------------------------------------------------------
def inventory_audio(audio_dir: Path) -> tuple:
    """遞归盘點音檔目录。回傳 (records, info)。

    records: [(num, Path), …] 按 num 排序;info: 副档名直方图/忽略档/重复。
    零命中 → RunnerError(明确報錯:搜了哪、找什麼)。
    """
    audio_dir = Path(audio_dir)
    if not audio_dir.is_dir():
        raise RunnerError(f"音檔目錄不存在:{audio_dir}")
    found: dict = {}
    dupes: list = []
    ignored: list = []
    ext_hist: dict = {}
    n_scanned = 0
    for root, _dirs, files in os.walk(audio_dir):
        for name in sorted(files):
            n_scanned += 1
            p = Path(root) / name
            m = RE_AUDIO_STEM.match(p.stem)
            if not m:
                if p.name.lower().startswith("rwc_p") and p.suffix.lower() in AUDIO_EXTS:
                    ignored.append(p)  # 像 RWC_P 但序号不符规格
                continue
            if p.suffix.lower() not in AUDIO_EXTS:
                ignored.append(p)  # 命名對但副档名不在支援清單
                continue
            num = int(m.group(1))
            ext_hist[p.suffix.lower()] = ext_hist.get(p.suffix.lower(), 0) + 1
            if num in found:
                dupes.append((num, found[num], p))
            else:
                found[num] = p
    if not found:
        exts = ", ".join(sorted(AUDIO_EXTS))
        raise RunnerError(
            f"音檔盘點零命中:{audio_dir}\n"
            f"  搜了 {n_scanned} 個檔案(遞归),没有符合 RWC_P### 且副档名在\n"
            f"  {exts} 的檔案。請確認解压已完成、--audio-dir 指到正確子目錄。\n"
            f"  被忽略但命名相近的檔案:{len(ignored)} 個"
            + (f"(例:{ignored[0].name})" if ignored else "")
        )
    records = [(num, found[num]) for num in sorted(found)]
    info = {"n_scanned": n_scanned, "ext_hist": ext_hist,
            "ignored": ignored, "dupes": dupes}
    return records, info


def scan_gt_dir(gt_dir: Path) -> tuple:
    """扫 GT 目录 → (by_num, ambiguous)。by_num: {序號: Path}。"""
    gt_dir = Path(gt_dir)
    if not gt_dir.is_dir():
        raise RunnerError(f"GT 目錄不存在:{gt_dir}")
    by_num: dict = {}
    ambiguous: list = []
    for p in sorted(gt_dir.glob("*.lab")):
        m = RE_GT_NAME.match(p.name)
        if not m:
            continue
        num = int(m.group(1))
        if num in by_num:
            ambiguous.append((num, by_num[num], p))
        else:
            by_num[num] = p
    return by_num, ambiguous


def pair_songs(records: list, gt_dir: Path, limit: int | None) -> tuple:
    """音檔 × GT 配對。回傳 (pairs, missing_gt, by_num)。

    --limit 先套用在音檔序號排序后的清单上(缺 GT 回報也只限本次要跑的範囲)。
    """
    by_num, ambiguous = scan_gt_dir(gt_dir)
    if ambiguous:
        raise RunnerError(
            f"GT 目錄有同序號多檔(無法唯一配對):"
            + "; ".join(f"N{n:03d}: {a.name} vs {b.name}" for n, a, b in ambiguous[:5])
        )
    if limit is not None:
        if limit <= 0:
            raise RunnerError(f"--limit 必須為正整數,實際 {limit}")
        records = records[:limit]
    pairs: list = []
    missing_gt: list = []
    for num, audio in records:
        gt = by_num.get(num)
        if gt is None:
            missing_gt.append((num, audio))
            continue
        pairs.append(SongPair(num=num, song_id=f"RWC_P{num:03d}",
                              audio=audio, gt=gt))
    return pairs, missing_gt, by_num


# ---------------------------------------------------------------------------
# 路徑規劃(resume 判断用)
# ---------------------------------------------------------------------------
def pred_path(pred_dir: Path, pair: SongPair) -> Path:
    return pred_dir / f"{pair.song_id}.lab"


def staging_song_dir(staging_dir: Path, pair: SongPair) -> Path:
    return staging_dir / pair.song_id


def score_path(score_dir: Path, pair: SongPair) -> Path:
    return score_dir / f"{pair.song_id}.json"


def find_json(json_dir: Path, pair: SongPair) -> Path | None:
    """找已存在的 stage0 JSON:先正規化 song_id,再音檔 stem。"""
    for cand in (json_dir / f"{pair.song_id}.json",
                 json_dir / (pair.audio.stem + ".json")):
        if cand.is_file():
            return cand
    return None


def json_is_valid(path: Path) -> tuple:
    """stage0 JSON 完整性:(存在, 可用, 说明)。可用 = 可解析且 chords 非空。"""
    if not path.is_file():
        return False, False, "缺 JSON"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return True, False, f"JSON 损坏({exc})"
    chords = data.get("chords") if isinstance(data, dict) else None
    if not isinstance(chords, list) or not chords:
        return True, False, "chords 为空"
    return True, True, f"{len(chords)} 段"


def _atomic_write_text(path: Path, text: str) -> None:
    import os
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
        ) as tf:
            tmp_path = Path(tf.name)
            tf.write(text)
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def staging_complete(song_staging: Path, gt_src: Path) -> bool:
    """四詞彙 staging 完整 = 四檔皆存在且內容 SHA-256 與來源 GT 相同。"""
    import hashlib
    try:
        src_hash = hashlib.sha256(gt_src.read_bytes()).hexdigest()
    except OSError:
        return False
    for stem in VOCAB_STEMS:
        p = song_staging / f"{stem}.lab"
        try:
            if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != src_hash:
                return False
        except OSError:
            return False
    return True


def _is_finite_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def score_json_is_valid(path: Path) -> tuple:
    """計分 JSON 完整性:(存在, 可用, 说明)。"""
    if not path.is_file():
        return False, False, "缺計分結果"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return True, False, f"計分 JSON 损坏({exc})"
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, list) or not files:
        return True, False, "計分 JSON 無 files"
    required_keys = {"vocabulary", "csr", "scorable_s", "excluded_s", "gt_duration_s"}
    for idx, row in enumerate(files):
        if not isinstance(row, dict) or not required_keys.issubset(row.keys()):
            return True, False, f"計分 JSON 第 {idx} 列缺必要欄位"
        if not isinstance(row.get("vocabulary"), str) or not row["vocabulary"]:
            return True, False, f"計分 JSON 第 {idx} 列 vocabulary 無效"
        csr = row.get("csr")
        if csr is not None and not _is_finite_num(csr):
            return True, False, f"計分 JSON 第 {idx} 列數值無效"
        for k in ("scorable_s", "excluded_s", "gt_duration_s"):
            val = row.get(k)
            if not _is_finite_num(val) or val < 0:
                return True, False, f"計分 JSON 第 {idx} 列數值無效"
    return True, True, f"{len(files)} 列"


def read_manifest(score_dir: Path) -> dict | None:
    p = score_dir / MANIFEST_NAME
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def write_manifest(score_dir: Path, shift: float) -> None:
    _atomic_write_text(
        score_dir / MANIFEST_NAME,
        json.dumps({"tool": "stage1_rwc", "version": __version__,
                    "shift_seconds": shift}, ensure_ascii=False, indent=2),
    )


# ---------------------------------------------------------------------------
# 指令构造(純函数;--self-test 直接验证)
# ---------------------------------------------------------------------------
def build_stage0_cmd(audios: list, json_dir: Path, device: str) -> list:
    return [PY, str(STAGE0_SCRIPT), *[str(a) for a in audios],
            "-o", str(json_dir), "--device", device, "--preview", "0"]


def build_convert_cmd(json_path: Path, lab_path: Path, shift: float) -> list:
    cmd = [PY, str(JSON2LAB_SCRIPT), str(json_path), "-o", str(lab_path)]
    if shift:
        cmd += ["--shift-seconds", f"{shift:g}"]
    return cmd


def build_score_cmd(song_staging: Path, pred: Path, score_out: Path) -> list:
    gts = [str(song_staging / f"{stem}.lab") for stem in VOCAB_STEMS]
    return [PY, str(HARNESS_SCRIPT), *gts,
            "--pred", str(pred), "--lenient-gt", "--json", str(score_out)]


# ---------------------------------------------------------------------------
# corpus WCSR 聚合(與 harness aggregate_wcsr 同公式)
# ---------------------------------------------------------------------------
def aggregate_wcsr(song_results: list) -> dict:
    """從逐曲計分結果聚合 corpus WCSR = Σ(CSR_i×dur_i)/Σdur_i(csr=None 跳过)。

    song_results: [{"song_id":…, "rows": [<score JSON files 列>, …]}, …]
    回傳 {vocab: float|None}。
    """
    by_vocab: dict = {}
    for song in song_results:
        for row in song.get("rows", []):
            v = row.get("vocabulary")
            if v is None:
                continue
            by_vocab.setdefault(v, []).append(row)
    out = {}
    for vocab in VOCAB_ORDER:
        rows = by_vocab.get(vocab, [])
        num = den = 0.0
        for row in rows:
            csr = row.get("csr")
            dur = row.get("gt_duration_s")
            if csr is None or dur is None or not (_is_finite_num(csr) and _is_finite_num(dur)):
                continue
            num += csr * dur
            den += dur
        out[vocab] = (num / den) if den > 0 else None
    return out


def csr_of(song: dict, vocab: str) -> float | None:
    for row in song.get("rows", []):
        if row.get("vocabulary") == vocab:
            return row.get("csr")
    return None


def fmt_pct(x) -> str:
    return "  n/a" if x is None else f"{x * 100:6.2f}%"


# ---------------------------------------------------------------------------
# 首曲對齊檢查(資訊性;不自動修正)
# ---------------------------------------------------------------------------
def alignment_check(pair: SongPair, pred: Path, match_window: float = 10.0,
                    max_gt: int = 5) -> str:
    """比較 stage0 前幾個和弦 vs GT 前幾列,回報偏移建議。回傳報告文字。"""
    gt_rows = parse_lab(pair.gt)
    pred_rows = parse_lab(pred)
    lines = [f"首曲對齊檢查:{pair.song_id}(GT={pair.gt.name} | pred={pred.name})"]
    lines.append("  GT  前 3 列:" + " | ".join(
        f"{s:.3f}→{e:.3f} {lab}" for s, e, lab in gt_rows[:3]))
    lines.append("  pred前 3 列:" + " | ".join(
        f"{s:.3f}→{e:.3f} {lab}" for s, e, lab in pred_rows[:3]))
    gt_span = (gt_rows[0][0], gt_rows[-1][1])
    pred_span = (pred_rows[0][0], pred_rows[-1][1])
    lines.append(f"  span:GT {gt_span[0]:.3f}→{gt_span[1]:.3f}s"
                 f"({gt_span[1] - gt_span[0]:.1f}s)| "
                 f"pred {pred_span[0]:.3f}→{pred_span[1]:.3f}s"
                 f"({pred_span[1] - pred_span[0]:.1f}s)")
    # 偏移估计:GT 前 max_gt 個非 N 段,在 pred ±match_window 内找同標籤段
    offsets = []
    checked = 0
    for gs, ge, glab in gt_rows:
        if glab == "N" or checked >= max_gt:
            continue
        checked += 1
        best = None
        for ps, pe, plab in pred_rows:
            if plab != glab:
                continue
            if abs(ps - gs) <= match_window:
                if best is None or abs(ps - gs) < abs(best - gs):
                    best = ps
        if best is not None:
            offsets.append(best - gs)
    if offsets:
        med = statistics.median(offsets)
        lines.append(f"  偏移估计(前 {len(offsets)} 個可比和弦的中位數):"
                     f"{med:+.3f}s(正值 = 預測比 GT 晚)")
        lines.append(f"  → 若为系統性偏移,重跑加 --shift-seconds {med:.3f}"
                     f"(平移定义 t → t − S;本检查不自動修改)")
    else:
        lines.append(f"  前 {max_gt} 個 GT 和弦在 pred ±{match_window:.0f}s 内"
                     f"找不到同標籤段——無法估计偏移(可能記法差异大或時間軸大幅错位)")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def run(args) -> int:
    audio_dir = Path(args.audio_dir)
    gt_dir = Path(args.gt_dir)
    json_dir = Path(args.json_dir)
    pred_dir = Path(args.pred_dir)
    staging_dir = Path(args.staging_dir)
    score_dir = Path(args.score_dir)

    # -- Step 1:音檔盤點 --
    print(f"[1/6] 音檔盤點:{audio_dir}")
    records, info = inventory_audio(audio_dir)
    ext_txt = ", ".join(f"{k}×{v}" for k, v in sorted(info["ext_hist"].items()))
    nums = [n for n, _ in records]
    print(f"  找到 {len(records)} 首音檔(扫描 {info['n_scanned']} 檔;"
          f"副档名:{ext_txt})")
    print(f"  序號範圍:P{nums[0]:03d}…P{nums[-1]:03d}")
    if info["dupes"]:
        for num, first, dup in info["dupes"][:5]:
            print(f"  [警告] 序号重复 P{num:03d}:用 {first},忽略 {dup}")
        print(f"  [警告] 共 {len(info['dupes'])} 個重复(取第一條;不同路徑同序號需人工確認)")
    if info["ignored"]:
        print(f"  [警告] {len(info['ignored'])} 個命名相近但副档名不支援的檔案被忽略:"
              + ", ".join(p.name for p in info["ignored"][:5]))

    # -- Step 2:GT 配對 --
    print(f"[2/6] GT 配對:{gt_dir}(RWC_P### ↔ N###-*.lab)")
    pairs, missing_gt, _ = pair_songs(records, gt_dir, args.limit)
    if not pairs:
        raise RunnerError(
            f"配對後沒有可用曲:音檔 {len(records)} 首、GT 目錄 {gt_dir} 无对应"
            + (f";缺 GT:{len(missing_gt)} 首" if missing_gt else ""))
    if missing_gt:
        print(f"  [錯誤] {len(missing_gt)} 首音檔找不到對應 GT(前 5:"
              + ", ".join(f"P{n:03d}" for n, _ in missing_gt[:5]) + ")")
        if not args.dry_run:
            raise RunnerError("音檔缺 GT——請確認 --gt-dir 與音檔序號")
    if args.limit is not None:
        print(f"  --limit {args.limit}:取前 {len(pairs)} 首")
    print(f"  配對成功 {len(pairs)} 首"
          + (f"(例:{pairs[0].song_id} ↔ {pairs[0].gt.name})" if pairs else ""))

    # -- Step 3:resume 扫描 --
    print("[3/6] resume 扫描(已存在且完整 → 跳过)")
    manifest = read_manifest(score_dir)
    shift = args.shift_seconds
    # manifest 记录上次使用的平移量;改变 → 预测与计分全部重做(stage0 JSON 不受平移影响,仍复用)。
    # 無 manifest(首次執行)= 不 stale:既有完整結果照樣复用(符合 resume 預設)。
    stale = manifest is not None and manifest.get("shift_seconds") != shift
    if manifest is None:
        print(f"  無 manifest({score_dir / MANIFEST_NAME})——首次執行;既有完整結果仍复用")
    elif stale:
        print(f"  [注意] manifest 记录的 shift={manifest.get('shift_seconds')} ≠ "
              f"本次 --shift-seconds {shift} → 預測與計分全部重做(stage0 JSON 仍复用)")
    need_stage0, need_convert, need_stage_gt, need_score = [], [], [], []
    n_json_ok = n_pred_ok = n_stag_ok = n_score_ok = 0
    for pair in pairs:
        audio_mtime = pair.audio.stat().st_mtime_ns if pair.audio.is_file() else 0
        jp = find_json(json_dir, pair)
        json_ok = (
            jp is not None
            and json_is_valid(jp)[1]
            and jp.stat().st_mtime_ns >= audio_mtime
        )
        will_run_stage0 = not (json_ok and not args.force)
        if not will_run_stage0:
            n_json_ok += 1
        else:
            # --force 連 stage0 一起重跑(昂貴;只改平移用 --shift-seconds,
            # 只重計分可刪 score-dir——stage0 JSON 不受平移/計分影響)
            need_stage0.append(pair)
        pp = pred_path(pred_dir, pair)
        jp_mtime = jp.stat().st_mtime_ns if (jp is not None and jp.is_file()) else 0
        pred_fresh = (
            not will_run_stage0
            and not args.force
            and not stale
            and pp.is_file()
            and pp.stat().st_mtime_ns >= jp_mtime
        )
        if pred_fresh:
            n_pred_ok += 1
        else:
            need_convert.append(pair)
        sd = staging_song_dir(staging_dir, pair)
        gt_fresh = (not args.force) and staging_complete(sd, pair.gt)
        if gt_fresh:
            n_stag_ok += 1
        else:
            need_stage_gt.append(pair)
        gt_mtime = pair.gt.stat().st_mtime_ns if pair.gt.is_file() else 0
        sp = score_path(score_dir, pair)
        score_ok = (
            pred_fresh
            and gt_fresh
            and not args.force
            and not stale
            and score_json_is_valid(sp)[1]
            and sp.stat().st_mtime_ns >= max(pp.stat().st_mtime_ns, gt_mtime)
        )
        if score_ok:
            n_score_ok += 1
        else:
            need_score.append(pair)
    print(f"  stage0 JSON:已有 {n_json_ok}/{len(pairs)} → 需跑 {len(need_stage0)}")
    print(f"  預測 .lab:已有 {n_pred_ok}/{len(pairs)} → 需转換 {len(need_convert)}")
    print(f"  GT staging:已有 {n_stag_ok}/{len(pairs)} → 需複製 {len(need_stage_gt)}")
    print(f"  計分結果:已有 {n_score_ok}/{len(pairs)} → 需计計 {len(need_score)}")
    if args.dry_run:
        print("\n[dry-run] 以下为规划(不执行):")
        if need_stage0:
            cmd = build_stage0_cmd([p.audio for p in need_stage0], json_dir, args.device)
            show = cmd[:3] + [f"…共 {len(need_stage0)} 個音檔…"] + cmd[-6:]
            print("  stage0(單次批次呼叫):")
            print("   ", " ".join(str(x) for x in show))
        else:
            print("  stage0:無缺口")
        if need_convert:
            ids = "、".join(p.song_id for p in need_convert[:5])
            shift_note = f" --shift-seconds {shift:g}" if shift else ""
            print(f"  转换:{ids}…共 {len(need_convert)} 首 → tools\\json2lab.py"
                  + shift_note)
        else:
            print("  转换:無缺口")
        ids = "、".join(p.song_id for p in need_stage_gt[:5])
        print(f"  GT staging:{ids}…共 {len(need_stage_gt)} 首 → 每首 4 檔("
              + "/".join(VOCAB_STEMS) + ".lab)")
        ids = "、".join(p.song_id for p in need_score[:5])
        print(f"  計分:{ids}…共 {len(need_score)} 首 → 每首 1 次呼叫(4 GT + --pred"
              " --lenient-gt --json)")
        if need_score:
            sample = build_score_cmd(staging_song_dir(staging_dir, need_score[0]),
                                     pred_path(pred_dir, need_score[0]),
                                     score_path(score_dir, need_score[0]))
            print("  計分指令範例(第一首):")
            print("   ", " ".join(sample))
        print(f"  corpus WCSR:聚合 {len(pairs)} 曲 → Σ(CSR×dur)/Σdur(五詞彙)")
        problems = len(missing_gt)
        print(f"\n[dry-run] 规划完成:配對 {len(pairs)} 首;問題 {problems} 個"
              + ("" if problems == 0 else "(見上方 [錯誤])"))
        return 2 if problems else 0

    # -- Step 4:stage0 批次 --
    failed: dict = {}  # song_id -> 原因
    if need_stage0:
        print(f"[4/6] stage0 分析:{len(need_stage0)} 首(單次批次呼叫,"
              f"模型只載入一次;output={json_dir})")
        json_dir.mkdir(parents=True, exist_ok=True)
        prev_stats: dict[str, tuple[int, int]] = {}
        if args.force:
            for p in need_stage0:
                old_jp = find_json(json_dir, p)
                if old_jp is not None and old_jp.is_file():
                    st = old_jp.stat()
                    prev_stats[p.song_id] = (st.st_mtime_ns, st.st_size)
        cmd = build_stage0_cmd([p.audio for p in need_stage0], json_dir, args.device)
        r = subprocess.run(cmd)  # 继承 stdout/stderr:进度直接可见
        if r.returncode != 0:
            print(f"  [錯誤] stage0 exit={r.returncode};已完成的 JSON 会被下次 resume 识别",
                  file=sys.stderr)
            if args.force:
                for p in need_stage0:
                    cur_jp = find_json(json_dir, p)
                    if cur_jp is None or not cur_jp.is_file():
                        failed[p.song_id] = f"stage0 --force 失敗(exit={r.returncode})"
                    elif p.song_id in prev_stats:
                        st = cur_jp.stat()
                        if (st.st_mtime_ns, st.st_size) == prev_stats[p.song_id]:
                            failed[p.song_id] = f"stage0 --force 失敗(exit={r.returncode})且未更新舊 JSON"
        still = [p for p in need_stage0 if find_json(json_dir, p) is None
                 or not json_is_valid(find_json(json_dir, p))[1]]
        if still:
            print(f"  [錯誤] stage0 後仍缺 {len(still)} 首 JSON:"
                  + ", ".join(p.song_id for p in still[:10]), file=sys.stderr)
    else:
        print("[4/6] stage0:無缺口(全部复用)")

    # 损坏 JSON 的曲(有檔但不可用)→ 记入失败,继续其他曲
    for pair in pairs:
        if pair.song_id in failed:
            continue
        jp = find_json(json_dir, pair)
        if jp is None or not json_is_valid(jp)[1]:
            failed[pair.song_id] = f"stage0 JSON 缺失/损坏({jp})"

    # -- Step 5:转换 + staging + 对齐检查 + 计分 --
    write_manifest(score_dir, shift)
    pred_dir.mkdir(parents=True, exist_ok=True)
    staging_dir.mkdir(parents=True, exist_ok=True)
    score_dir.mkdir(parents=True, exist_ok=True)

    song_results: list = []
    align_done = False
    convert_ids = {p.song_id for p in need_convert}
    stagegt_ids = {p.song_id for p in need_stage_gt}
    score_ids = {p.song_id for p in need_score}
    for i, pair in enumerate(pairs, 1):
        tag = f"[5/6] ({i}/{len(pairs)}) {pair.song_id}"
        if pair.song_id in failed:
            print(f"{tag}:跳過({failed[pair.song_id]})")
            continue
        jp = find_json(json_dir, pair)
        pp = pred_path(pred_dir, pair)
        sd = staging_song_dir(staging_dir, pair)
        sp = score_path(score_dir, pair)

        # 转换
        if pair.song_id in convert_ids:
            r = subprocess.run(build_convert_cmd(jp, pp, shift),
                               capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            if r.returncode != 0:
                msg = (r.stderr or r.stdout or "").strip().splitlines()
                failed[pair.song_id] = f"json2lab 失敗:{msg[-1] if msg else f'exit {r.returncode}'}"
                print(f"{tag}:转换失敗 → {failed[pair.song_id]}")
                continue
            first_line = (r.stdout or "").strip().splitlines()
            print(f"{tag}:转换 → {pp.name}"
                  + (f" | {first_line[0].split('|', 1)[1].strip()}" if first_line and "|" in first_line[0] else ""))
        else:
            print(f"{tag}:转换复用 {pp.name}")

        # 首曲对齐检查(第一首有预测的曲;资讯性)
        if not align_done and pp.is_file():
            try:
                print(alignment_check(pair, pp))
            except RunnerError as exc:
                print(f"  [警告] 对齐检查失败:{exc}")
            align_done = True

        # GT staging
        if pair.song_id in stagegt_ids:
            sd.mkdir(parents=True, exist_ok=True)
            for stem in VOCAB_STEMS:
                shutil.copyfile(pair.gt, sd / f"{stem}.lab")
            print(f"{tag}:GT staging → {sd}(4 檔)")
        else:
            print(f"{tag}:GT staging 复用")

        # 计分(单首 1 次呼叫 → 五词汇)
        if pair.song_id in score_ids:
            r = subprocess.run(build_score_cmd(sd, pp, sp),
                               capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            if r.returncode != 0:
                tail = (r.stderr or r.stdout or "").strip().splitlines()
                failed[pair.song_id] = f"harness exit={r.returncode}:{tail[-1] if tail else ''}"
                print(f"{tag}:计分失敗 → {failed[pair.song_id]}")
                continue
            _exists, ok, detail = score_json_is_valid(sp)
            if not ok:
                failed[pair.song_id] = f"計分 JSON 不可用({detail})"
                print(f"{tag}:{failed[pair.song_id]}")
                continue
            data = json.loads(sp.read_text(encoding="utf-8"))
            rows = data["files"]
            dur = rows[0].get("gt_duration_s", 0.0)
            song_results.append({"song_id": pair.song_id, "rows": rows,
                                 "gt_duration_s": dur})
            scores = " ".join(f"{v}={fmt_pct(csr_of({'rows': rows}, v)).strip()}"
                              for v in VOCAB_ORDER)
            mm = next((x for x in rows if x["vocabulary"] == "majmin"), None)
            excl = f"{mm['excluded_s']:.0f}s" if mm else "?"
            n_warn = (r.stderr or "").count("警告")  # RWC GT 詞彙外標籤lenient警告(預期內)
            warn_note = f" | lenient警告 {n_warn}" if n_warn else ""
            print(f"{tag}:计分完成 | {scores} | majmin排除 {excl}{warn_note}")
        else:
            _exists, ok, detail = score_json_is_valid(sp)
            if ok:
                data = json.loads(sp.read_text(encoding="utf-8"))
                rows = data["files"]
                dur = rows[0].get("gt_duration_s", 0.0)
                song_results.append({"song_id": pair.song_id, "rows": rows,
                                     "gt_duration_s": dur})
                print(f"{tag}:计分的复用 | {detail}")
            else:
                print(f"{tag}:计分結果不可用({detail})——重跑或 --force")
                failed[pair.song_id] = f"旧计分結果不可用({detail})"

    # -- Step 6:聚合 + 报表 --
    print("\n[6/6] 逐曲表 + corpus WCSR 聚合")
    wcsr = aggregate_wcsr(song_results)
    total_dur = sum(s["gt_duration_s"] for s in song_results)
    header = (f"{'曲':<10}{'dur':>9}{'root':>9}{'majmin':>9}{'7ths':>9}"
              f"{'m-inv':>9}{'7-inv':>9}{'mm排除':>9}")
    print("\n" + header)
    print("─" * len(header.expandtabs()))
    for s in sorted(song_results, key=lambda x: x["song_id"]):
        mm = next((x for x in s["rows"] if x["vocabulary"] == "majmin"), None)
        excl = f"{mm['excluded_s']:.0f}s" if mm else "?"
        print(f"{s['song_id']:<10}{s['gt_duration_s']:>8.1f}s"
              f"{fmt_pct(csr_of(s, 'root')):>9}{fmt_pct(csr_of(s, 'majmin')):>9}"
              f"{fmt_pct(csr_of(s, 'sevenths')):>9}{fmt_pct(csr_of(s, 'majmin_inv')):>9}"
              f"{fmt_pct(csr_of(s, 'sevenths_inv')):>9}{excl:>9}")
    print("─" * len(header.expandtabs()))
    print("corpus WCSR(曲長加權,Σ(CSR×dur)/Σdur):"
          + "  ".join(f"{v}={fmt_pct(wcsr[v]).strip()}" for v in VOCAB_ORDER))
    print(f"  (n={len(song_results)} 曲可計分,總時長 {total_dur:.1f}s)")
    print(f"校準參考:{CALIBRATION}")
    if failed:
        print(f"\n失败 {len(failed)} 首:")
        for sid, why in sorted(failed.items()):
            print(f"  {sid}:{why}")

    # summary.json
    summary = {
        "tool": "stage1_rwc", "version": __version__,
        "audio_dir": str(audio_dir), "gt_dir": str(gt_dir),
        "shift_seconds": shift, "device": args.device, "limit": args.limit,
        "n_paired": len(pairs), "n_scored": len(song_results),
        "n_failed": len(failed),
        "corpus_wcsr": wcsr, "total_scorable_duration_s": total_dur,
        "per_song": [
            {"song_id": s["song_id"], "gt_duration_s": s["gt_duration_s"],
             "csr": {row["vocabulary"]: row.get("csr") for row in s["rows"]},
             "majmin_scorable_s": next((x["scorable_s"] for x in s["rows"]
                                        if x["vocabulary"] == "majmin"), None),
             "majmin_excluded_s": next((x["excluded_s"] for x in s["rows"]
                                        if x["vocabulary"] == "majmin"), None)}
            for s in sorted(song_results, key=lambda x: x["song_id"])
        ],
        "failed": dict(sorted(failed.items())),
        "calibration": CALIBRATION,
    }
    summary_path = score_dir / "summary.json"
    _atomic_write_text(summary_path, json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\nsummary → {summary_path}")
    return 1 if failed else 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="階段 1 RWC-Pop 端到端評估回路 runner"
                    "(盤點→stage0→json2lab→staging→計分→corpus WCSR)",
    )
    parser.add_argument("--audio-dir", type=Path, default=None,
                        help="RWC 音檔目錄(遞归盘點 RWC_P###;解压後指向含音檔的子目錄)")
    parser.add_argument("--gt-dir", type=Path, default=DEFAULT_GT_DIR,
                        help=f"RWC GT 目錄(預設 {DEFAULT_GT_DIR})")
    parser.add_argument("--json-dir", type=Path, default=REPO_ROOT / "results" / "rwc",
                        help="stage0 JSON 目錄(預設 results\\rwc)")
    parser.add_argument("--pred-dir", type=Path,
                        default=REPO_ROOT / "results" / "rwc-pred",
                        help="转换後預測 .lab 目錄(預設 results\\rwc-pred)")
    parser.add_argument("--staging-dir", type=Path,
                        default=REPO_ROOT / "results" / "rwc-gt-vocab",
                        help="GT 四詞彙 staging 目錄(預設 results\\rwc-gt-vocab)")
    parser.add_argument("--score-dir", type=Path,
                        default=REPO_ROOT / "results" / "rwc-scores",
                        help="計分 JSON + summary 目錄(預設 results\\rwc-scores)")
    parser.add_argument("--limit", type=int, default=None,
                        help="只跑前 N 首(按 RWC_P 序號排序;首曲對齊驗證用 1)")
    parser.add_argument("--shift-seconds", type=float, default=0.0,
                        help="全局平移 t → t − S(秒)。S>0 = 預測整體比 GT 晚,"
                             "需提前對齊。改变此值会自動重转换+重计分")
    parser.add_argument("--force", action="store_true",
                        help="全部重跑含 stage0(忽略 resume;昂貴——只重計分請刪 score-dir)")
    parser.add_argument("--dry-run", action="store_true",
                        help="只盘點/配對/规划指令,不执行任何寫入")
    parser.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"],
                        help="stage0 模型裝置(預設 auto;轉發給 stage0_analyze.py)")
    parser.add_argument("--self-test", action="store_true",
                        help="合成自我測試(WCSR 公式/配對/平移/resume;不需音檔)")
    args = parser.parse_args(argv)

    if args.self_test:
        return run_self_test()
    if args.audio_dir is None:
        parser.error("需要 --audio-dir(或使用 --self-test)")
    try:
        return run(args)
    except RunnerError as exc:
        print(f"錯誤:{exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n中斷——resume 状態在磁盤上,直接重跑即可续跑", file=sys.stderr)
        return 130


# ---------------------------------------------------------------------------
# 自我測試(--self-test;合成數據,不需音檔/GT/模型)
# ---------------------------------------------------------------------------
def run_self_test() -> int:
    n_pass = n_fail = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal n_pass, n_fail
        if ok:
            n_pass += 1
        else:
            n_fail += 1
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))

    print(f"stage1_rwc 自我測試(v{__version__});合成數據,不需音檔")

    # (a) corpus WCSR 聚合公式(验收例:兩曲 10s@100% + 10s@50% → 75%)
    print("\n(a) corpus WCSR 聚合公式")
    songs = [
        {"song_id": "RWC_P001", "rows": [
            {"vocabulary": "root", "csr": 1.0, "gt_duration_s": 10.0},
            {"vocabulary": "majmin", "csr": 1.0, "gt_duration_s": 10.0}]},
        {"song_id": "RWC_P002", "rows": [
            {"vocabulary": "root", "csr": 0.5, "gt_duration_s": 10.0},
            {"vocabulary": "majmin", "csr": 0.5, "gt_duration_s": 10.0}]},
    ]
    w = aggregate_wcsr(songs)
    check("WCSR = (1.0×10 + 0.5×10)/20 = 0.75",
          w["majmin"] is not None and abs(w["majmin"] - 0.75) < 1e-9,
          f"majmin={w['majmin']}")
    check("root 同公式", abs(w["root"] - 0.75) < 1e-9, f"root={w['root']}")
    check("未出现詞彙 → None", w["sevenths"] is None)
    # csr=None 跳过(harness 同语义)
    songs2 = [
        {"song_id": "A", "rows": [{"vocabulary": "majmin", "csr": None, "gt_duration_s": 10.0}]},
        {"song_id": "B", "rows": [{"vocabulary": "majmin", "csr": 0.5, "gt_duration_s": 10.0}]},
    ]
    w2 = aggregate_wcsr(songs2)
    check("csr=None 的曲跳过(不進分母)", abs(w2["majmin"] - 0.5) < 1e-9,
          f"={w2['majmin']}")
    # 不等長 case:加權≠算術平均(防「分母變成曲數」的突變存活)
    songs3 = [
        {"song_id": "A", "rows": [{"vocabulary": "majmin", "csr": 1.0, "gt_duration_s": 10.0}]},
        {"song_id": "B", "rows": [{"vocabulary": "majmin", "csr": 0.5, "gt_duration_s": 30.0}]},
    ]
    w3 = aggregate_wcsr(songs3)
    check("不等長加權 = (1.0×10 + 0.5×30)/40 = 0.625(≠算術平均 0.75)",
          abs(w3["majmin"] - 0.625) < 1e-9, f"={w3['majmin']}")
    # 與 harness aggregate_wcsr 交叉验证(同不等長輸入,runner 與 harness 结果一致)
    sys.path.insert(0, str(REPO_ROOT))
    import stage1_evaluate  # noqa: E402  (唯讀)
    h_rows = [{"vocabulary": "majmin", "csr": 1.0, "gt_duration_s": 10.0},
              {"vocabulary": "majmin", "csr": 0.5, "gt_duration_s": 30.0}]
    hw = stage1_evaluate.aggregate_wcsr(h_rows)["majmin"]
    check("與 harness aggregate_wcsr 结果一致",
          abs(hw - 0.625) < 1e-9 and abs(w3["majmin"] - hw) < 1e-9,
          f"harness={hw} runner={w3['majmin']}")

    # (b) 音檔盘點 + 配對(合成目錄树)
    print("\n(b) 盤點 + 配對")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        audio = td / "audio"
        (audio / "sub").mkdir(parents=True)
        (audio / "RWC_P001.wav").write_bytes(b"x")
        (audio / "sub" / "RWC_P100.flac").write_bytes(b"x")
        (audio / "notes.txt").write_text("x", encoding="utf-8")
        (audio / "RWC_PXYZ.wav").write_bytes(b"x")        # 序號不符 → 忽略
        (audio / "RWC_P002.xyz").write_bytes(b"x")        # 副档名不支援 → 忽略
        recs, info = inventory_audio(audio)
        check("盤點:找到 2 首(遞归)、忽略 2 個",
              [n for n, _ in recs] == [1, 100] and len(info["ignored"]) == 2,
              f"recs={[n for n, _ in recs]} ignored={[p.name for p in info['ignored']]}")
        check("副档名直方图", info["ext_hist"] == {".wav": 1, ".flac": 1},
              str(info["ext_hist"]))
        # 重复序号
        (audio / "dup" ).mkdir()
        (audio / "dup" / "RWC_P001.wav").write_bytes(b"x")
        recs2, info2 = inventory_audio(audio)
        check("重复序号被報告(取第一條)",
              len(info2["dupes"]) == 1 and info2["dupes"][0][0] == 1,
              str(info2["dupes"]))
        # 零命中 → RunnerError
        empty = td / "empty"
        empty.mkdir()
        try:
            inventory_audio(empty)
            check("零命中明確報錯", False, "未拋錯")
        except RunnerError as exc:
            check("零命中明確報錯", "零命中" in str(exc), str(exc)[:60])
        # 配對
        gt_dir = td / "gt"
        gt_dir.mkdir()
        (gt_dir / "N001-M01-T01.lab").write_text(
            "0.000\t1.000\tC:maj\n", encoding="utf-8")
        (gt_dir / "N100-M07-T10.lab").write_text(
            "0.000\t1.000\tG:maj\n", encoding="utf-8")
        pairs, missing, _ = pair_songs(recs, gt_dir, None)
        check("配對:P001↔N001、P100↔N100",
              [(p.num, p.gt.name) for p in pairs] ==
              [(1, "N001-M01-T01.lab"), (100, "N100-M07-T10.lab")],
              str([(p.num, p.gt.name) for p in pairs]))
        check("song_id 正規化(3 位數)", pairs[0].song_id == "RWC_P001"
              and pairs[1].song_id == "RWC_P100")
        # 缺 GT
        (audio / "RWC_P55.wav").write_bytes(b"x")
        recs3, _ = inventory_audio(audio)
        _, missing3, _ = pair_songs(recs3, gt_dir, None)
        check("缺 GT 被報告", [n for n, _ in missing3] == [55], str(missing3))
        # --limit
        pairs_l, _, _ = pair_songs(recs3, gt_dir, 1)
        check("--limit 1 只取第一首", len(pairs_l) == 1 and pairs_l[0].num == 1)

    # (c) 平移构造 + 指令构造
    print("\n(c) 指令构造(平移/批次/计分)")
    cmd = build_convert_cmd(Path("a.json"), Path("b.lab"), 0.0)
    check("shift=0 不加旗標", "--shift-seconds" not in cmd)
    cmd = build_convert_cmd(Path("a.json"), Path("b.lab"), 0.25)
    check("shift≠0 加 --shift-seconds", cmd[-2:] == ["--shift-seconds", "0.25"], str(cmd[-2:]))
    cmd = build_stage0_cmd([Path("x.wav"), Path("y.wav")], Path("out"), "cpu")
    check("stage0 指令含 -o/--device/--preview 0",
          cmd[1] == str(STAGE0_SCRIPT) and "-o" in cmd and "--preview" in cmd
          and cmd[-1] == "0" and "cpu" in cmd, " ".join(cmd[:4]))
    with tempfile.TemporaryDirectory() as td:
        sd = Path(td) / "N001"
        cmd = build_score_cmd(sd, Path("p.lab"), Path("s.json"))
        gts = cmd[2:6]  # [PY, HARNESS, <4 個 GT>, --pred, …]
        check("計分指令:4 個 GT + --pred + --lenient-gt + --json",
              len(gts) == 4 and {Path(g).name for g in gts} ==
              {f"{s}.lab" for s in VOCAB_STEMS}
              and cmd[6:] == ["--pred", str(Path("p.lab")),
                              "--lenient-gt", "--json", str(Path("s.json"))],
              " ".join(Path(g).name for g in gts) + " | " + " ".join(cmd[6:]))

    # (d) resume / manifest stale 逻辑
    print("\n(d) resume / manifest")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        score_dir = td / "scores"
        check("無 manifest → None", read_manifest(score_dir) is None)
        write_manifest(score_dir, 0.5)
        check("manifest 讀回 shift=0.5", read_manifest(score_dir)["shift_seconds"] == 0.5)
        check("shift 改变 → stale",
              read_manifest(score_dir)["shift_seconds"] != 0.25)
        check("shift 相同 → 不 stale",
              read_manifest(score_dir)["shift_seconds"] == 0.5)
        # JSON 完整性
        good = td / "good.json"
        good.write_text(json.dumps({"chords": [{"start": 0.0, "end": 1.0, "chord": "C:maj"}]}),
                        encoding="utf-8")
        check("有效 JSON → 可用", json_is_valid(good) == (True, True, "1 段"))
        bad = td / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        check("损坏 JSON → 不可用", json_is_valid(bad)[1] is False)
        empty = td / "empty.json"
        empty.write_text(json.dumps({"chords": []}), encoding="utf-8")
        check("空 chords → 不可用", json_is_valid(empty)[1] is False)
        check("缺檔 → (False,…)", json_is_valid(td / "nope.json")[0] is False)
        # staging 完整性
        gt = td / "gt.lab"
        gt.write_text("0.000\t1.000\tC:maj\n", encoding="utf-8")
        sd = td / "stage" / "RWC_P001"
        check("staging 不完整 → False", not staging_complete(sd, gt))
        sd.mkdir(parents=True)
        for stem in VOCAB_STEMS:
            shutil.copyfile(gt, sd / f"{stem}.lab")
        check("staging 四檔齐 → True", staging_complete(sd, gt))
        # 大小不符:C:maj7 比 C:maj 长 1 字元(同长度标签测不出大小差异)
        (sd / "majmin.lab").write_text("0.000\t1.000\tC:maj7\n", encoding="utf-8")
        check("staging 大小不符 → False", not staging_complete(sd, gt))

    # (e) 首曲對齊檢查(合成 GT + 平移過的 pred)
    print("\n(e) 首曲對齊檢查")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        gt = td / "N001-M01-T01.lab"
        gt.write_text(
            "0.000\t0.104\tN\n0.104\t1.858\tAb:min\n1.858\t3.000\tC:maj\n",
            encoding="utf-8")
        pair = SongPair(num=1, song_id="RWC_P001", audio=Path("x.wav"), gt=gt)
        pred_shift = td / "pred.lab"
        pred_shift.write_text(
            "0.250\t0.354\tN\n0.354\t2.108\tAb:min\n2.108\t3.250\tC:maj\n",
            encoding="utf-8")  # 整体比 GT 晚 0.25s
        report = alignment_check(pair, pred_shift)
        check("報告含偏移 +0.250s", "+0.250" in report, report.replace("\n", " | ")[:120])
        check("報告含 --shift-seconds 建议", "--shift-seconds 0.250" in report)
        check("報告含 GT/pred 前 3 列與 span", "GT  前 3 列" in report and "span" in report)

    print(f"\n自我測試總結:{n_pass} 過 / {n_fail} 掛")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n中斷——resume 状態在磁盤上,直接重跑即可续跑", file=sys.stderr)
        sys.exit(130)