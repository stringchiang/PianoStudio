"""階段 3:旋律抽取 + lead sheet v1(Demucs → Basic Pitch → 量化/拼譜 → music21 → 譜)。

把「任意歌」的旋律抽出來、與既有 A2 和弦序列組裝成 lead sheet(旋律單譜+和弦符號):
MIDI + MusicXML + PDF + melody.json + 人工校訂清单;SheetSage2 A/B 见 stage3_ab.py。

規格:Docs/design-stage3-melody-leadsheet.md(逐节遵守;§8.1/stage2 §8.1 為已實測
API 陷阱;選參結果 P1 写死——C:\\Temp\\opencode\\stage3-spike\\sel5\\selection-report.md)。
管線(§3):
    [D] Demucs vocals → [E] Basic Pitch → [G][Q] 網格/量化 → [K] key/拼譜
    → [S] music21 lead sheet → MIDI+MusicXML → MuseScore PDF → [R] round-trip/記帳

模組分工(§11;單檔 <800 行規則):
    stage3_common.py      共用:錯誤/資料結構/BP 參數組/選參常量/schema 鍵
    stage3_separate.py    [D] demucs + no-vocal gate
    stage3_melody.py      [E] basic pitch + P0/P1 + 后處理過濾
    stage3_quantize.py    [G][Q] 網格(reuse stage2_grid)+ 16 分量化
    stage3_keyspelling.py [K] K-S key + spelling 規則表 + source 標記
    stage3_score.py       [S] music21 lead sheet + 匯出 + round-trip 驗證
    stage3_pipeline.py    [R] 编排 + violations + melody/leadsheet/proofread 記帳
    stage3_selftest.py    §14 自我測試(9 項;--self-test 委派此處)
    stage3_ab.py          [AB] SheetSage2 编排 + 對比 + 報告(主 venv;独立 CLI)
    stage3_leadsheet.py   本檔:CLI 入口

用法(§11):
    python stage3_leadsheet.py --audio-dir audio --audio-dir Datasets\\rwc\\RWC-P `
        --json-dir results\\test-smooth-snap --json-dir results\\rwc-smooth-snap `
        --out-dir results\\stage3-v1 [--only RWC_P041,...] `
        [--demucs-model htdemucs_ft] [--bp-params P0|P1] [--key <tonic><mode>] `
        [--limit N] [--self-test] [--force] [--no-pdf]

exit code:0=全部成功;1=有曲失敗(violations/round-trip/產物);2=設定/輸入錯誤。
确定性(§8.2):melody.json/leadsheet.json/proofread.md/.mid 無時間戳 → 同輸入重跑
byte-identical;.musicxml/.pdf 内容等價即可(UUID/時戳/字型輪換差異)。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from stage3_common import BP_CHOSEN_SET, LeadSheetError  # noqa: E402
from stage3_pipeline import (  # noqa: E402
    collect_inputs, output_is_ready, process_song, sanitize_stage3_song_id)
from stage3_separate import DEMUCS_DEFAULT_MODEL  # noqa: E402
from stage3_selftest import run_self_test  # noqa: E402


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="階段 3:旋律抽取 + lead sheet v1(音訊 → melody+chords 譜 "
                    "MIDI+MusicXML+PDF+proofread;規格 "
                    "Docs/design-stage3-melody-leadsheet.md)")
    parser.add_argument("--audio-dir", type=Path, action="append", default=None,
                        help="音檔目錄(可重複;PowerShell 不展開 glob、自行比對)")
    parser.add_argument("--json-dir", type=Path, action="append", default=None,
                        help="輸入 A2 JSON 目錄(可重複)")
    parser.add_argument("--out-dir", type=Path, default=None,
                        help="輸出目錄(每首一個子目錄 <song_id>/)")
    parser.add_argument("--only", default=None,
                        help="逗號分隔 song_id(audio stem == json stem)")
    parser.add_argument("--demucs-model", default=DEMUCS_DEFAULT_MODEL,
                        help=f"Demucs 變體(預設 {DEMUCS_DEFAULT_MODEL};§4)")
    parser.add_argument("--bp-params", choices=["P0", "P1"], default=BP_CHOSEN_SET,
                        help="Basic Pitch 參數組(預設 P1=§5.2 選定組;P0 僅 provenance)")
    parser.add_argument("--key", default=None,
                        help="手動覆盖 key(例:Am、G#m、Db;§7.1;覆蓋時 estimate 仍記帳)")
    parser.add_argument("--limit", type=int, default=None,
                        help="只跑前 N 首(--only 之後再截)")
    parser.add_argument("--self-test", action="store_true",
                        help="合成自我測試(§14;不需音檔/demucs/BP)")
    parser.add_argument("--force", action="store_true",
                        help="忽略 resume,全部重跑")
    parser.add_argument("--no-pdf", action="store_true",
                        help="跳過 MuseScore PDF(不阻塞 MIDI/MusicXML)")
    args = parser.parse_args(argv)

    if args.self_test:
        return run_self_test()
    if not args.audio_dir or not args.json_dir or args.out_dir is None:
        print("錯誤:--audio-dir、--json-dir 与 --out-dir 為必填(--self-test 除外)",
              file=sys.stderr)
        return 2
    only = [t.strip() for t in args.only.split(",")] if args.only else None
    try:
        picked = collect_inputs(args.json_dir, args.audio_dir, only, args.limit)
    except LeadSheetError as exc:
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
    print(f"階段 3 lead sheet v1:{len(picked)} 首 | demucs={args.demucs_model} "
          f"bp={args.bp_params} key={args.key or '(K-S 估計)'} out={args.out_dir}")
    failures: dict[str, str] = {}
    n_ok = 0
    for i, (song_id, jp, ap) in enumerate(picked, 1):
        safe_id = sanitize_stage3_song_id(song_id)
        song_out = args.out_dir / safe_id
        if not args.force and output_is_ready(
            song_out, bp_set=args.bp_params, key_override=args.key, no_pdf=args.no_pdf
        ):
            print(f"[{i}/{len(picked)}] {safe_id}:resume(輸出已存在且過 schema)→ 跳過")
            n_ok += 1
            continue
        print(f"[{i}/{len(picked)}] {song_id} …", end=" ", flush=True)
        try:
            r = process_song(jp, ap, args.out_dir, args.demucs_model,
                             args.bp_params, args.key, args.no_pdf)
        except (LeadSheetError, OSError, json.JSONDecodeError) as exc:
            failures[song_id] = str(exc)
            print(f"失敗:{exc}")
            continue
        except Exception as exc:   # demucs/BP/music21/MuseScore 未預期錯誤 → 如實報告
            failures[song_id] = f"{type(exc).__name__}: {exc}"
            print(f"失敗:{type(exc).__name__}: {exc}")
            continue
        nv = len(r["violations"])
        pdf_txt = ("ok" if r["pdf"].get("ok")
                   else f"skip({r['pdf'].get('skipped') or r['pdf'].get('error')})")
        rt = "ok" if r["roundtrip_ok"] else \
            f"FAIL({r['rt_midi']['diff'] or r['rt_xml']['diff']})"
        warn = f" | warnings {len(r['warnings'])}" if r["warnings"] else ""
        print(f"小節 {r['n_measures']} | notes {r['n_notes']}(片段 {r['n_fragments']})"
              f" | key {r['key']}(margin {r['key_margin']})"
              f" | violations {nv} | roundtrip {rt} | pdf {pdf_txt}{warn}")
        if nv or not r["roundtrip_ok"] or not (r["pdf"].get("ok")
                                               or r["pdf"].get("skipped")):
            failures[song_id] = (f"violations={nv} "
                                 f"roundtrip_ok={r['roundtrip_ok']} pdf={r['pdf']}")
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