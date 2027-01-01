"""階段 0 CLI:對任一首歌輸出「和弦序列 + beat grid」。

里程碑定義見 research/accompaniment-chord-survey.md I 章「階段 0」。

管線:
    音訊 → BTC 和弦偵測(HF 包裝 puar-playground/btc-chord)
         → Beat This! 節拍/下拍追蹤
         → JSON(和弦時間線 + beats + downbeats + 速度估計)

用法:
    python stage0_analyze.py audio/song.mp3
    python stage0_analyze.py audio/*.mp3 -o results
    python stage0_analyze.py audio/song.mp3 --majmin      # 25 類 maj/min 詞彙
    python stage0_analyze.py audio/song.mp3 --device cpu

輸出:
    results/<音檔名>.json  —— 完整結果(供後續階段消費)
    stdout                 ——  Humans可讀摘要:速度、小節數、和弦進行預覽
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np


def fmt_ts(t: float) -> str:
    """秒 → 'm:ss.mmm'。"""
    minutes, seconds = divmod(max(t, 0.0), 60)
    return f"{int(minutes)}:{seconds:06.3f}"


def merge_repeats(chords: list[dict]) -> list[dict]:
    """合併相鄰同和弦段落,讓預覽更好讀。"""
    merged: list[dict] = []
    for seg in chords:
        if merged and merged[-1]["chord"] == seg["chord"]:
            merged[-1]["end"] = seg["end"]
        else:
            merged.append(dict(seg))
    return merged


def estimate_tempo(beats: np.ndarray) -> float | None:
    """由 beat 間距中位數估計 BPM(全局粗估,非逐段 tempo)。"""
    if len(beats) < 2:
        return None
    ibis = np.diff(beats)
    ibis = ibis[(ibis > 0.1) & (ibis < 3.0)]  # 20–600 BPM 以外的離群值不算
    if len(ibis) == 0:
        return None
    return float(60.0 / np.median(ibis))


def count_measures(beats: np.ndarray, downbeats: np.ndarray) -> int | None:
    if len(beats) == 0 or len(downbeats) == 0:
        return None
    return int(len(downbeats))


def resolve_device(requested: str) -> str:
    import torch

    if requested == "auto":
        return "cuda" if torch.cuda.is_available() else "cpu"
    if requested == "cuda" and not torch.cuda.is_available():
        print("警告:要求 cuda 但 torch.cuda.is_available() 為 False,退回 cpu", file=sys.stderr)
        return "cpu"
    return requested


AUDIO_EXTS = {".wav", ".mp3", ".flac", ".ogg", ".oga", ".m4a", ".aac", ".opus", ".wma"}
DEFAULT_BTC_REVISION: str | None = None


def expand_inputs(paths: list[Path]) -> list[Path]:
    """展開輸入:支援目录、萬用字串(PowerShell 不会自動展開 glob)、單檔。"""
    out: list[Path] = []
    for p in paths:
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            out.extend(sorted(q for q in p.iterdir() if q.is_file() and q.suffix.lower() in AUDIO_EXTS))
        elif p.parent.exists():
            matches = sorted(m for m in p.parent.glob(p.name) if m.is_file())
            if matches:
                out.extend(matches)
            else:
                out.append(p)  # 留給呼叫端報錯
        else:
            out.append(p)
    return out


def load_btc(device: str, large_voca: bool, revision: str | None = DEFAULT_BTC_REVISION):
    """載入 BTC 和弦模型。

    注意:刻意不走 AutoModel——實測 transformers 5.x 的
    AutoModel.from_pretrained() 不會把 large_voca kwarg 轉發給 custom
    from_pretrained(静默 no-op,大小词彙輸出 byte-identical)。
    改為 snapshot_download + 直接 import 自定义类。
    """
    import importlib

    from huggingface_hub import snapshot_download

    print(f"載入 BTC 和弦模型(large_voca={large_voca}, device={device})…", file=sys.stderr)
    dl_kwargs = {}
    if revision:
        dl_kwargs["revision"] = revision
    else:
        print("  [警告] BTC revision 未固定；建議指定 --btc-revision 以確保可重現性", file=sys.stderr)
    repo = snapshot_download("puar-playground/btc-chord", **dl_kwargs)
    if repo not in sys.path:
        sys.path.insert(0, repo)
    mod = importlib.import_module("modeling_btc")
    return mod.BTCForChordRecognition.from_pretrained(
        "puar-playground/btc-chord", device=device, large_voca=large_voca
    )


def load_beat_this(device: str, checkpoint: str):
    from beat_this.inference import File2Beats

    print(f"載入 Beat This!(checkpoint={checkpoint}, device={device})…", file=sys.stderr)
    return File2Beats(checkpoint_path=checkpoint, device=device, dbn=False)


def analyze_one(audio_path: Path, btc, file2beats) -> dict:
    t0 = time.perf_counter()

    print(f"\n=== {audio_path.name} ===", file=sys.stderr)
    print("  和弦偵測(BTC)…", file=sys.stderr)
    chords_raw = btc.predict(str(audio_path))
    t1 = time.perf_counter()

    print("  節拍追蹤(Beat This!)…", file=sys.stderr)
    beats, downbeats = file2beats(str(audio_path))
    t2 = time.perf_counter()

    beats = np.asarray(beats, dtype=float)
    downbeats = np.asarray(downbeats, dtype=float)
    chords = [
        {"start": float(s["start"]), "end": float(s["end"]), "chord": s["chord"]}
        for s in chords_raw
    ]

    result = {
        "audio": str(audio_path),
        "chords": chords,
        "beats": [float(b) for b in beats],
        "downbeats": [float(d) for d in downbeats],
        "tempo_bpm_estimate": estimate_tempo(beats),
        "n_chord_segments": len(chords),
        "n_beats": int(len(beats)),
        "n_measures": count_measures(beats, downbeats),
        "timing_sec": {"chords": round(t1 - t0, 2), "beats": round(t2 - t1, 2)},
    }
    print(
        f"  完成:和弦 {result['timing_sec']['chords']}s / 節拍 {result['timing_sec']['beats']}s",
        file=sys.stderr,
    )
    return result


def print_summary(result: dict, merged: list[dict], preview_n: int) -> None:
    r = result
    print(f"\n──── {Path(r['audio']).name} ────")
    tempo = r["tempo_bpm_estimate"]
    tempo_str = f"{tempo:.1f} BPM" if tempo is not None else "N/A"
    print(
        f"速度 ≈ {tempo_str}(全局粗估)| "
        f"beats={r['n_beats']} 小節數≈{r['n_measures']} | "
        f"和弦段={r['n_chord_segments']}(合并後 {len(merged)})"
    )
    if not r["beats"]:
        print("(沒有偵測到 beat)")
    print(f"\n和弦進行(前 {min(preview_n, len(merged))} 段,合并相鄰同和弦):")
    for seg in merged[:preview_n]:
        print(f"  [{fmt_ts(seg['start'])} → {fmt_ts(seg['end'])}]  {seg['chord']}")
    if len(merged) > preview_n:
        print(f"  … 其余 {len(merged) - preview_n} 段見 JSON")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="階段 0:對任一首歌輸出和弦序列 + beat grid(BTC + Beat This!)",
    )
    parser.add_argument("audio", nargs="+", type=Path, help="音檔(wav/mp3/flac/…)")
    parser.add_argument(
        "-o", "--output-dir", type=Path, default=Path("results"),
        help="JSON 輸出目錄(預設 results/)",
    )
    parser.add_argument(
        "--majmin", action="store_true",
        help="用 25 類 maj/min 詞彙(預設為 170 類 large_voca)",
    )
    parser.add_argument(
        "--device", default="auto", choices=["auto", "cuda", "cpu"],
        help="模型運算裝置(預設 auto:CUDA→CPU)",
    )
    parser.add_argument(
        "--checkpoint", default="final0",
        help="Beat This checkpoint 名稱(預設 final0;首次使用會自動下載,約 78MB)",
    )
    parser.add_argument(
        "--preview", type=int, default=40,
        help="stdout 預覽的和弦段數(預設 40;0=不預覽)",
    )
    parser.add_argument(
        "--btc-revision", default=DEFAULT_BTC_REVISION,
        help="固定 puar-playground/btc-chord 的 git commit/tag revision",
    )
    args = parser.parse_args(argv)

    args.audio = expand_inputs(args.audio)
    for p in args.audio:
        if not p.is_file():
            print(f"錯誤:找不到音檔 {p}", file=sys.stderr)
            return 2

    device = resolve_device(args.device)
    large_voca = not args.majmin

    btc = load_btc(device, large_voca, revision=args.btc_revision)
    file2beats = load_beat_this(device, args.checkpoint)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    stem_counts: dict[str, int] = {}
    for ap in args.audio:
        stem_key = ap.stem.lower() if sys.platform == "win32" else ap.stem
        stem_counts[stem_key] = stem_counts.get(stem_key, 0) + 1
    seen_stems: dict[str, int] = {}
    for audio_path in args.audio:
        result = analyze_one(audio_path, btc, file2beats)
        result["meta"] = {
            "btc_large_voca": large_voca,
            "beat_this_checkpoint": args.checkpoint,
            "device": device,
        }
        stem_key = audio_path.stem.lower() if sys.platform == "win32" else audio_path.stem
        if stem_counts.get(stem_key, 0) > 1:
            idx = seen_stems.get(stem_key, 0) + 1
            seen_stems[stem_key] = idx
            out_name = f"{audio_path.parent.name}__{audio_path.stem}_{idx}.json"
        else:
            out_name = f"{audio_path.stem}.json"
        out_path = args.output_dir / out_name
        out_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"  JSON → {out_path}", file=sys.stderr)

        merged = merge_repeats(result["chords"])
        if args.preview > 0:
            print_summary(result, merged, args.preview)

    return 0


if __name__ == "__main__":
    # Windows 主控台/管預設 cp950,中文與特殊符號(≈、─、…)會編碼失敗;强制 UTF-8
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())