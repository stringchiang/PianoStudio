"""階段 0 驗證工具:results/*.json → MIDI + 合成 WAV。

目的:把和弦/節拍偵測結果變成「听得到的东西」,与原曲 A/B 对照,
验证 JSON 品质(階段 0 的「肉眼检查」升级成「耳朵检查」)。

用法:
    python stage0_render.py results/*.json        # 每份 JSON → 同名 .mid + _chords.wav
    python stage0_render.py results/song.json --no-wav
    python stage0_render.py results/song.json -o rendered/

Voicing(規則式 v0,为階段 2 voicing engine 的陽春預覽):
    低音:根音 @ octave 2,整段持續
    右手:根音位置和弦音 @ octave 3+,預設在段内每個 beat 重新發音一次
    (stabs 模式,用 JSON 的 beat grid 對齊;--no-stabs 則整段持續)
    'N' 段跳過(留白);不明和弦性質会警告並用根音+降三度+五度 fallback
"""

from __future__ import annotations

import argparse
import json
import sys
import wave
from pathlib import Path

import numpy as np

# Harte 記譜 → 根音半音数(含常见降名;BTC 输出以升记号为主)
ROOTS = {
    "C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4,
    "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9,
    "A#": 10, "Bb": 10, "B": 11,
}

# 和弦性質 → 相对根音的半音位置
QUALITIES = {
    "": [0, 4, 7], "maj": [0, 4, 7], "major": [0, 4, 7],
    "min": [0, 3, 7], "m": [0, 3, 7], "minor": [0, 3, 7],
    "dim": [0, 3, 6], "dim7": [0, 3, 6, 9],
    "aug": [0, 4, 8], "+": [0, 4, 8],
    "7": [0, 4, 7, 10], "dom7": [0, 4, 7, 10],
    "maj7": [0, 4, 7, 11],
    "min7": [0, 3, 7, 10], "m7": [0, 3, 7, 10],
    "hdim7": [0, 3, 6, 10],
    "minMaj7": [0, 3, 7, 11], "mMaj7": [0, 3, 7, 11], "minmaj7": [0, 3, 7, 11],
    "6": [0, 4, 7, 9], "maj6": [0, 4, 7, 9],
    "min6": [0, 3, 7, 9], "m6": [0, 3, 7, 9],
    "sus4": [0, 5, 7], "sus2": [0, 2, 7],
    "9": [0, 4, 7, 10, 14], "maj9": [0, 4, 7, 11, 14],
    "min9": [0, 3, 7, 10, 14], "m9": [0, 3, 7, 10, 14],
    "5": [0, 7],
}

# 未知性質的保守 fallback:根音 + 三度(降三度猜 minor)+ 五度
FALLBACK_INTERVALS = [0, 3, 7]


def expand_inputs(paths: list[Path]) -> list[Path]:
    """展開輸入:支援目录、萬用字串(PowerShell 不会自動展開 glob)、單檔。"""
    out: list[Path] = []
    for p in paths:
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            out.extend(sorted(q for q in p.iterdir() if q.is_file() and q.suffix.lower() == ".json"))
        elif p.parent.exists():
            matches = sorted(m for m in p.parent.glob(p.name) if m.is_file())
            if matches:
                out.extend(matches)
            else:
                out.append(p)  # 留給呼叫端報錯
        else:
            out.append(p)
    return out


def parse_chord(symbol: str) -> tuple[int, list[int]] | None:
    """Harte 記譜 → (根音 pc, 音程清單);'N'/空 → None。

    回傳 None 代表無和弦;未知性質不报错,用 fallback 並由呼叫端記錄警告。
    """
    if symbol in ("N", "X") or not symbol:
        return None
    root_s, _, qual = symbol.partition(":")
    root_pc = ROOTS.get(root_s)
    if root_pc is None:
        raise ValueError(f"无法解析的根音:{root_s!r}(来自 {symbol!r})")
    qual_base, _, _bass = qual.partition("/")
    intervals = QUALITIES.get(qual_base)
    if intervals is None:
        intervals = QUALITIES.get(qual_base.lower())
    if intervals is None:
        intervals = FALLBACK_INTERVALS
        print(f"  警告:未知和弦性質 {qual!r}({symbol!r}),用根音+降三度+五度代替", file=sys.stderr)
    return root_pc, intervals


def voice_chord(root_pc: int, intervals: list[int]) -> tuple[tuple[int, int], list[tuple[int, int]]]:
    """規則式 v0 voicing → (低音 note, 右手和弦音 notes)。

    低音根音 @ octave 2(C2–B2),右手根音位置 @ octave 3+(C3–B3 起)。
    """
    bass = (36 + root_pc, 70)
    right_root = 48 + root_pc
    tones = [(right_root + iv, 85) for iv in intervals]
    return bass, tones


def build_notes(
    chords: list[dict],
    beats: list[float] | None = None,
    stabs: bool = True,
    stab_every: int = 1,
) -> tuple[list[tuple[float, float, int, int]], list[str]]:
    """和弦時間線 → [(start, end, midi, velocity), ...] + 警告清單。

    stabs=True:低音整段持續;右手在段内每個 beat 重新發音一次
    (用 JSON 的 beat grid 對齊,接近实际伴奏譜的織度)。
    stab_every=N:每 N 個 beat 發音一次(N=2 即半速)。
    stabs=False:所有音整段持續(純和聲時間線渲染)。
    """
    if stab_every < 1:
        raise ValueError("stab_every must be >= 1")
    notes: list[tuple[float, float, int, int]] = []
    warnings: list[str] = []
    beat_list = [float(b) for b in (beats or [])]
    for seg in chords:
        symbol = seg["chord"]
        start, end = float(seg["start"]), float(seg["end"])
        parsed = parse_chord(symbol)
        if parsed is None:
            continue  # 'N' → 留白
        root_pc, intervals = parsed
        dur = max(0.08, (end - start) - 0.04)  # 段尾留微小縫隙,避免黏連
        bass, tones = voice_chord(root_pc, intervals)
        notes.append((start, start + dur, *bass))  # 低音整段持續

        in_seg: list[float] = []
        if stabs:
            cand = [(i, b) for i, b in enumerate(beat_list) if start - 0.15 <= b < end - 0.03]
            in_seg = [b for i, b in cand if i % stab_every == 0]
        if not in_seg:
            # 無 beat 可用(或 --no-stabs):整段持續
            for midi, vel in tones:
                notes.append((start, start + dur, midi, vel))
            continue
        for i, b in enumerate(in_seg):
            b_start = max(b, start)  # 不早於和弦切換點
            nxt = in_seg[i + 1] if i + 1 < len(in_seg) else end
            stab_end = min(nxt, end) - 0.03
            if stab_end - b_start < 0.08:  # 太貼段尾的 beat 不值得發音
                continue
            for midi, vel in tones:
                notes.append((b_start, stab_end, midi, vel))
        qual_base = symbol.partition(":")[2].partition("/")[0]
        if ":" in symbol and qual_base not in QUALITIES and qual_base.lower() not in QUALITIES:
            warnings.append(symbol)
    return notes, warnings


def write_midi(notes: list[tuple[float, float, int, int]], path: Path) -> None:
    import pretty_midi

    pm = pretty_midi.PrettyMIDI(initial_tempo=120)
    inst = pretty_midi.Instrument(program=0, is_drum=False, name="Chords (BTC)")
    for start, end, midi, vel in notes:
        inst.notes.append(pretty_midi.Note(velocity=vel, pitch=midi, start=start, end=end))
    pm.instruments.append(inst)
    pm.write(str(path))


# 类钢琴谐波堆叠(基音 + 4 次谐波,衰减随音高变慢)
_HARMONICS = [(1, 1.0), (2, 0.45), (3, 0.22), (4, 0.11), (5, 0.05)]
MAX_RENDER_DURATION_S = 1800.0


def render_wav(
    notes: list[tuple[float, float, int, int]],
    path: Path,
    sr: int = 44100,
) -> float:
    """把 note 清單合成類鋼琴音訊 → 16-bit mono WAV。回總時長(秒)。"""
    if not notes:
        raise ValueError("没有可渲染的音符('N' 全曲?)")
    max_end = max(end for _, end, _, _ in notes)
    if max_end > MAX_RENDER_DURATION_S:
        raise ValueError(f"渲染總長 {max_end:.1f}s 超過安全上限 {MAX_RENDER_DURATION_S:.0f}s")
    n = int((max_end + 0.6) * sr)  # 0.6s 尾巴
    buf = np.zeros(n, dtype=np.float32)

    for start, end, midi, vel in notes:
        s0 = int(start * sr)
        s1 = min(int(end * sr), n)
        if s1 <= s0:
            continue
        f0 = 440.0 * 2.0 ** ((midi - 69) / 12.0)
        t = np.arange(s1 - s0, dtype=np.float32) / sr
        sig = np.zeros_like(t)
        for k, amp in _HARMONICS:
            sig += amp * np.sin(2 * np.pi * f0 * k * t + k * 0.7)
        tau = 0.9 + max(0, 60 - midi) * 0.04  # 低音衰减慢
        env = np.exp(-t / tau)
        atk = min(int(0.008 * sr), len(env))
        if atk > 0:
            env[:atk] *= np.linspace(0.0, 1.0, atk, dtype=np.float32)
        rel = min(int(0.06 * sr), len(env))
        if rel > 0:
            env[-rel:] *= np.linspace(1.0, 0.0, rel, dtype=np.float32)
        buf[s0:s1] += (vel / 127.0) * sig * env

    peak = float(np.max(np.abs(buf)))
    if peak > 0:
        buf *= (0.85 / peak)
    buf *= 32767.0
    np.clip(buf, -32768.0, 32767.0, out=buf)
    pcm = buf.astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return max_end + 0.6


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="階段 0 驗證:和弦/節拍 JSON → MIDI + 合成 WAV(可听验证)",
    )
    parser.add_argument("json_files", nargs="+", type=Path, help="stage0_analyze.py 输出的 JSON")
    parser.add_argument(
        "-o", "--output-dir", type=Path, default=None,
        help="输出目錄(預設:各 JSON 所在目錄)",
    )
    parser.add_argument("--no-midi", action="store_true", help="不輸出 MIDI")
    parser.add_argument("--no-wav", action="store_true", help="不輸出 WAV")
    parser.add_argument(
        "--stabs", action=argparse.BooleanOptionalAction, default=True,
        help="右手在每拍重新發音(低音整段持續),贴近实际伴奏織度;--no-stabs 為純持續和弦(預設:開)",
    )
    parser.add_argument(
        "--stab-every", type=int, default=1,
        help="每 N 個 beat 右手發音一次(2=半速;适合 beat grid 锁到八分音符的歌,如慢板 ballad)",
    )
    parser.add_argument(
        "--suffix", default="",
        help="輸出檔名後綴(例:-halftime),避免覆盖主輸出",
    )
    parser.add_argument("--sr", type=int, default=44100, help="WAV 取樣率(預設 44100)")
    args = parser.parse_args(argv)

    if args.stab_every < 1:
        print("錯誤:--stab-every 必須 >= 1", file=sys.stderr)
        return 2
    if args.no_midi and args.no_wav:
        print("錯誤:--no-midi 与 --no-wav 同時使用就 nothing to do", file=sys.stderr)
        return 2

    args.json_files = expand_inputs(args.json_files)
    all_warnings: list[str] = []
    for json_path in args.json_files:
        if not json_path.is_file():
            print(f"錯誤:找不到 {json_path}", file=sys.stderr)
            return 2
        data = json.loads(json_path.read_text(encoding="utf-8"))
        out_dir = args.output_dir or json_path.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = json_path.stem

        notes, warnings = build_notes(data["chords"], data.get("beats"), args.stabs, args.stab_every)
        all_warnings.extend(f"{stem}: {w}" for w in warnings)

        print(f"\n=== {json_path.name} ===")
        n_chord_segs = sum(1 for c in data["chords"] if c["chord"] != "N")
        print(f"  和弦段 {n_chord_segs}/{len(data['chords'])}(其余为 N 留白)→ {len(notes)} 个音符")

        if not args.no_midi:
            mid_path = out_dir / f"{stem}{args.suffix}.mid"
            write_midi(notes, mid_path)
            print(f"  MIDI → {mid_path}")

        if not args.no_wav:
            wav_path = out_dir / f"{stem}{args.suffix}_chords.wav"
            dur = render_wav(notes, wav_path, sr=args.sr)
            print(f"  WAV  → {wav_path}({dur:.1f}s,含 0.6s 尾巴)")

    if all_warnings:
        print(f"\n注意:有 {len(all_warnings)} 个未知和弦性質(已用 fallback):")
        for w in all_warnings[:10]:
            print(f"  {w}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())