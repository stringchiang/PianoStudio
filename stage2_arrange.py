"""階段 2:伴奏實現 v1(規則式 voicing → MIDI → music21 → 譜 PDF)。

把 A2 平滑路徑(stage1_smooth snap 臂)的和弦 JSON(chords+beats+downbeats)
轉成可彈奏鋼琴伴奏譜:MIDI + MusicXML + PDF + 人工校訂清单。

規格:Docs/design-stage2-accompaniment.md(逐节遵守;§8.1 為已實測 API 陷阱)。
管線(§3):
    [A] 標籤解析 → [B] 小節構造 → [C] 和弦→小節分配/跨線切割
    → [D] voicing engine(候選生成 + voice-leading DP + 獨立檢查器)
    → [E] 節奏音型(stab/arp)→ [F] music21 Score → MIDI + MusicXML
    → [G] MuseScore 4 CLI → PDF;proofread.md + arrangement.json

模組分工(2026-12-25 純機械性拆分,行為零變動;單檔 ≤800 行規則):
    stage2_common.py    共用:ArrangeError/NoteEvent/路徑常量
    stage2_chords.py    §4 標籤解析(ROOTS/QUALITIES/parse_chord/omission)
    stage2_grid.py      §5 節拍網格與小節構造(estimate_grid/assign_slices)
    stage2_voicing.py   §6 voicing engine(候選生成/DP/獨立檢查器)
    stage2_pattern.py   §7 節奏音型(render_events/clip_to_measures)
    stage2_score.py     §8 調號/拼法/Score/PDF 匯出 + round-trip 驗證
    stage2_pipeline.py  單曲管線 [A]→[G] + proofread + resume 判断
    stage2_selftest.py  §12 自我測試(9 項;--self-test 委派此處)
    stage2_arrange.py   本檔:CLI 入口

用法(§9):
    python stage2_arrange.py --json-dir results\\rwc-smooth-snap `
        --json-dir results\\test-smooth-snap --out-dir results\\stage2-v1 `
        [--only RWC_P041,adele-someone-like-you] [--pattern stab] `
        [--n-policy rest] [--key-signature G#m] [--no-pdf] [--limit N] `
        [--self-test] [--force]

exit code:0=全部成功;1=有曲失敗(violations/round-trip/產物);2=設定/輸入錯誤。
确定性(§12.9):輸出档不含時間戳;同輸入重跑 → arrangement.json byte-identical。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from stage2_common import ArrangeError  # noqa: E402
from stage2_pipeline import (  # noqa: E402
    arrange_song, collect_json_files, output_is_ready, sanitize_stage2_song_id)
from stage2_selftest import run_self_test  # noqa: E402


# ---------------------------------------------------------------------------
# CLI(§9)
# ---------------------------------------------------------------------------
def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="階段 2:伴奏實現 v1(A2 和弦 JSON → 鋼琴伴奏譜 "
                    "MIDI+MusicXML+PDF+proofread;規格 Docs/design-stage2-accompaniment.md)")
    parser.add_argument("--json-dir", type=Path, action="append", default=None,
                        help="輸入 A2 JSON 目錄(可重複;10 首来自兩目錄)")
    parser.add_argument("--out-dir", type=Path, default=None,
                        help="輸出目錄(每首一個子目錄 <song_id>/)")
    parser.add_argument("--only", default=None,
                        help="逗號分隔 song_id(JSON stem 精確配對)")
    parser.add_argument("--pattern", choices=["stab", "arp"], default="stab",
                        help="節奏音型(預設 stab;§7)")
    parser.add_argument("--n-policy", choices=["rest", "hold"], default="rest",
                        help="N/X 段政策(預設 rest 留白;§4)")
    parser.add_argument("--key-signature", default=None,
                        help="手動覆盖調號(例:G#m、Cb、Am)")
    parser.add_argument("--no-pdf", action="store_true",
                        help="跳過 MuseScore PDF(不阻塞 MIDI/MusicXML)")
    parser.add_argument("--limit", type=int, default=None,
                        help="只跑前 N 首(--only 之後再截)")
    parser.add_argument("--self-test", action="store_true",
                        help="合成自我測試(§12;不需音檔)")
    parser.add_argument("--force", action="store_true",
                        help="忽略 resume,全部重跑")
    args = parser.parse_args(argv)

    if args.self_test:
        return run_self_test()
    if not args.json_dir or args.out_dir is None:
        print("錯誤:--json-dir 与 --out-dir 為必填(--self-test 除外)", file=sys.stderr)
        return 2
    only = [t.strip() for t in args.only.split(",")] if args.only else None
    try:
        picked = collect_json_files(args.json_dir, only, args.limit)
    except ArrangeError as exc:
        print(f"錯誤:{exc}", file=sys.stderr)
        return 2
    if not picked:
        print("錯誤:没有處理目标", file=sys.stderr)
        return 2

    try:
        args.out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"錯誤:無法建立輸出目錄 {args.out_dir}: {exc}", file=sys.stderr)
        return 2
    print(f"階段 2 伴奏 v1:{len(picked)} 首 | pattern={args.pattern} "
          f"n_policy={args.n_policy} out={args.out_dir}")
    failures: dict[str, str] = {}
    n_ok = 0
    for i, jp in enumerate(picked, 1):
        song_id = sanitize_stage2_song_id(jp.stem)
        arr_path = args.out_dir / song_id / "arrangement.json"
        if not args.force and output_is_ready(
            arr_path,
            pattern=args.pattern,
            n_policy=args.n_policy,
            key_override=args.key_signature,
            no_pdf=args.no_pdf,
            source_json=jp,
            check_key=True,
        ):
            print(f"[{i}/{len(picked)}] {song_id}:resume(輸出已存在且過 schema)→ 跳過")
            n_ok += 1
            continue
        print(f"[{i}/{len(picked)}] {song_id} …", end=" ", flush=True)
        try:
            r = arrange_song(jp, args.out_dir, args.pattern, args.n_policy,
                             args.key_signature, args.no_pdf)
        except (ArrangeError, OSError, json.JSONDecodeError) as exc:
            failures[song_id] = str(exc)
            print(f"失敗:{exc}")
            continue
        except Exception as exc:   # music21/MuseScore 等未預期錯誤 → 如實報告
            failures[song_id] = f"{type(exc).__name__}: {exc}"
            print(f"失敗:{type(exc).__name__}: {exc}")
            continue
        nv = len(r["violations"])
        pdf_txt = ("ok" if r["pdf"].get("ok")
                   else f"skip({r['pdf'].get('skipped') or r['pdf'].get('error')})")
        rt = "ok" if r["roundtrip_ok"] else f"FAIL({r['rt_midi']['diff'] or r['rt_xml']['diff']})"
        print(f"小節 {r['n_measures']} | 段 {r['n_slices']} | notes {r['n_notes']} "
              f"| violations {nv} | roundtrip {rt} | pdf {pdf_txt}")
        if nv or not r["roundtrip_ok"] or not (r["pdf"].get("ok") or r["pdf"].get("skipped")):
            failures[song_id] = f"violations={nv} roundtrip_ok={r['roundtrip_ok']} pdf={r['pdf']}"
        else:
            n_ok += 1

    print(f"\n──── aggregate ────\n  成功 {n_ok}/{len(picked)}"
          f"(violations=0 且 round-trip 過 且 pdf ok/skip 才計成功)")
    if failures:
        print(f"  失败 {len(failures)} 首:")
        for sid, why in sorted(failures.items()):
            print(f"    {sid}:{why}")
        return 1
    print("  全部成功。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
