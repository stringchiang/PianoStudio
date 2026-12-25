"""Subprocess worker running chunked MMS_FA forced alignment inside `.venv-lyrics`.

Decodes audio via `ffmpeg` + `soundfile` (never `torchaudio.load` on MP3),
runs `MMS_FA` in 30 s overlapping windows (5 s overlap, discarding 2.5 s inner
borders) stitched via `stitch_chunk_emissions`, performs Semi-Markov stanza
discovery, and outputs syllable-level `[start_s, end_s, confidence]` JSON.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

from pianosheet.lyrics_dp import discover_stanzas_semi_markov, stitch_chunk_emissions
from pianosheet.lyrics_parse import MMS_FA_LABELS

SAMPLE_RATE = 16000
CHUNK_SECONDS = 30.0
OVERLAP_SECONDS = 5.0


def _decode_audio_ffmpeg(audio_path: Path, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Decode arbitrary audio (including MP3) to mono float32 WAV via ffmpeg + soundfile."""
    import soundfile as sf  # type: ignore

    if not audio_path.is_file():
        raise FileNotFoundError(f"Vocal audio file not found: {audio_path}")

    with tempfile.TemporaryDirectory(prefix="ps_lyrics_wav_") as tmp_dir:
        tmp_wav = Path(tmp_dir) / "vocals_16k.wav"
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(audio_path),
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            str(tmp_wav),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0 or not tmp_wav.is_file():
            err = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(f"ffmpeg failed decoding {audio_path}: {err}")
        wav, sr = sf.read(str(tmp_wav), dtype="float32", always_2d=False)
        if sr != sample_rate:
            raise RuntimeError(f"Expected {sample_rate} Hz from ffmpeg, got {sr} Hz")
        if wav.ndim > 1:
            wav = np.mean(wav, axis=1)
        return np.asarray(wav, dtype=np.float32)


def _select_device(requested: str, torch_mod) -> str:
    req = (requested or "auto").strip().lower()
    if req == "cuda":
        if torch_mod.cuda.is_available():
            return "cuda"
        return "cpu"
    if req == "cpu":
        return "cpu"
    return "cuda" if torch_mod.cuda.is_available() else "cpu"


def _compute_chunked_emissions(
    wav: np.ndarray,
    model,
    device: str,
    torch_mod,
) -> tuple[np.ndarray, float]:
    """Run MMS_FA acoustic model in 30 s windows with 5 s overlap and stitch log-probs."""
    n_samples = int(wav.shape[0])
    total_dur_s = n_samples / float(SAMPLE_RATE)
    if n_samples == 0:
        return np.zeros((0, len(MMS_FA_LABELS)), dtype=np.float32), 0.02

    chunk_samples = int(round(CHUNK_SECONDS * SAMPLE_RATE))
    overlap_samples = int(round(OVERLAP_SECONDS * SAMPLE_RATE))
    step_samples = max(1, chunk_samples - overlap_samples)

    chunks_lp: list[np.ndarray] = []
    pos = 0
    with torch_mod.inference_mode():
        while pos < n_samples:
            end = min(n_samples, pos + chunk_samples)
            seg = wav[pos:end]
            if seg.shape[0] < 400:  # < 25 ms tail pad
                seg = np.pad(seg, (0, 400 - seg.shape[0]))
            tensor = torch_mod.from_numpy(seg).unsqueeze(0).to(device)
            emission, _ = model(tensor)
            # MMS_FA outputs log-softmax [B, T, C]
            lp = emission[0].detach().to("cpu", dtype=torch_mod.float32).numpy()
            chunks_lp.append(lp)
            if end >= n_samples:
                break
            pos += step_samples

    first_chunk_dur = min(n_samples, chunk_samples) / float(SAMPLE_RATE)
    if chunks_lp and chunks_lp[0].shape[0] > 0:
        frame_dur_s = first_chunk_dur / float(chunks_lp[0].shape[0])
    else:
        frame_dur_s = 0.02

    overlap_frames = int(round(OVERLAP_SECONDS / max(1e-4, frame_dur_s)))
    stitched = stitch_chunk_emissions(chunks_lp, overlap_frames=overlap_frames)
    if stitched.shape[0] > 0 and total_dur_s > 0.0:
        frame_dur_s = total_dur_s / float(stitched.shape[0])
    return stitched, frame_dur_s


def _detect_vocal_segments(
    wav: np.ndarray,
    n_frames: int,
    frame_dur_s: float,
    min_gap_s: float = 0.8,
    min_seg_s: float = 0.25,
) -> list[tuple[int, int]]:
    """Lightweight RMS VAD returning `(start_frame, end_frame)` pairs over emission frames."""
    if n_frames <= 0:
        return []
    hop = max(1, int(round(frame_dur_s * SAMPLE_RATE)))
    rms = np.zeros(n_frames, dtype=np.float32)
    for i in range(n_frames):
        s = i * hop
        e = min(wav.shape[0], s + hop)
        if e > s:
            block = wav[s:e]
            rms[i] = float(np.sqrt(np.mean(block * block)))
    peak = float(np.max(rms)) if rms.size else 0.0
    if peak < 1e-4:
        return [(0, n_frames)]

    thresh = max(1e-4, peak * 0.08)
    active = rms >= thresh

    raw_segs: list[tuple[int, int]] = []
    start: int | None = None
    for i, flag in enumerate(active):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            raw_segs.append((start, i))
            start = None
    if start is not None:
        raw_segs.append((start, n_frames))

    if not raw_segs:
        return [(0, n_frames)]

    # Merge short gaps
    min_gap_frames = int(round(min_gap_s / max(1e-4, frame_dur_s)))
    merged: list[tuple[int, int]] = [raw_segs[0]]
    for s, e in raw_segs[1:]:
        ps, pe = merged[-1]
        if s - pe <= min_gap_frames:
            merged[-1] = (ps, e)
        else:
            merged.append((s, e))

    # Drop tiny noise blips
    min_seg_frames = max(1, int(round(min_seg_s / max(1e-4, frame_dur_s))))
    kept = [(s, e) for s, e in merged if (e - s) >= min_seg_frames]
    return kept if kept else [(0, n_frames)]


def _build_stanza_char_targets(
    stanza: dict,
    char_to_id: dict[str, int],
) -> tuple[list[int], list[tuple[int, int]], list[dict]]:
    """Flatten stanza tokens into MMS_FA character targets and token slice bounds."""
    targets: list[int] = []
    token_slices: list[tuple[int, int]] = []
    meta_list: list[dict] = []

    for ln in stanza.get("lines", ()):
        line_id = ln.get("id", "")
        for tok in ln.get("tokens", ()):
            raw_align = str(tok.get("align_token", "")).lower()
            ids = [char_to_id[ch] for ch in raw_align if ch in char_to_id]
            if not ids:
                ids = [char_to_id.get("a", 1)]
            start_idx = len(targets)
            targets.extend(ids)
            end_idx = len(targets)
            token_slices.append((start_idx, end_idx))
            meta_list.append(
                {
                    "line_id": line_id,
                    "text": tok.get("surface", ""),
                    "align_token": raw_align,
                    "syllabic": tok.get("syllabic", "single"),
                    "lang": tok.get("lang", "en"),
                }
            )
    return targets, token_slices, meta_list


def _score_segment_stanza(
    seg_lp: np.ndarray,
    targets: list[int],
    torch_mod,
    forced_align_fn,
) -> float:
    """Return mean per-frame log-prob score for aligning `targets` to `seg_lp`."""
    if seg_lp.shape[0] == 0 or not targets:
        return -10.0
    if seg_lp.shape[0] < len(targets):
        # Insufficient frames for this stanza in this segment
        return -10.0 - 0.1 * (len(targets) - seg_lp.shape[0])
    try:
        ep = torch_mod.from_numpy(seg_lp).unsqueeze(0)
        tg = torch_mod.tensor([targets], dtype=torch_mod.int32)
        _, scores = forced_align_fn(ep, tg, blank=0)
        return float(scores[0].mean().item())
    except Exception:
        return -10.0


def _align_span_syllables(
    span_lp: np.ndarray,
    span_start_frame: int,
    frame_dur_s: float,
    span_idx: int,
    stanza_idx: int,
    stanza: dict,
    char_to_id: dict[str, int],
    torch_mod,
    forced_align_fn,
    merge_tokens_fn,
) -> list[dict]:
    """Run forced alignment on a matched span and map back to syllable-level timings."""
    targets, token_slices, meta_list = _build_stanza_char_targets(stanza, char_to_id)
    if not meta_list:
        return []
    n_frames = span_lp.shape[0]
    span_start_s = span_start_frame * frame_dur_s
    span_end_s = (span_start_frame + n_frames) * frame_dur_s

    if n_frames < len(targets):
        # Graceful proportional fallback when audio span is shorter than target chars
        dur = max(0.05, span_end_s - span_start_s)
        step = dur / len(meta_list)
        out_fb: list[dict] = []
        for idx, meta in enumerate(meta_list):
            s_s = span_start_s + idx * step
            e_s = s_s + step
            out_fb.append(
                {
                    **meta,
                    "span_idx": span_idx,
                    "stanza_idx": stanza_idx,
                    "start_s": round(s_s, 4),
                    "end_s": round(e_s, 4),
                    "confidence": 0.35,
                }
            )
        return out_fb

    ep = torch_mod.from_numpy(span_lp).unsqueeze(0)
    tg = torch_mod.tensor([targets], dtype=torch_mod.int32)
    labels, scores = forced_align_fn(ep, tg, blank=0)
    token_spans = merge_tokens_fn(labels[0], scores[0].exp())

    if len(token_spans) != len(targets):
        # Defensive proportional fallback
        dur = max(0.05, span_end_s - span_start_s)
        step = dur / len(meta_list)
        return [
            {
                **meta,
                "span_idx": span_idx,
                "stanza_idx": stanza_idx,
                "start_s": round(span_start_s + idx * step, 4),
                "end_s": round(span_start_s + (idx + 1) * step, 4),
                "confidence": 0.4,
            }
            for idx, meta in enumerate(meta_list)
        ]

    syllables: list[dict] = []
    for meta, (a, b) in zip(meta_list, token_slices):
        group = token_spans[a:b]
        st_f = span_start_frame + int(group[0].start)
        en_f = span_start_frame + int(group[-1].end)
        conf = float(np.mean([float(sp.score) for sp in group]))
        syllables.append(
            {
                **meta,
                "span_idx": span_idx,
                "stanza_idx": stanza_idx,
                "start_s": round(st_f * frame_dur_s, 4),
                "end_s": round(max(st_f + 1, en_f) * frame_dur_s, 4),
                "confidence": round(max(0.0, min(1.0, conf)), 4),
            }
        )
    return syllables


def run_worker_request(request: dict) -> dict:
    """Execute full chunked MMS_FA alignment for a parsed lyrics request dict."""
    import torch  # type: ignore
    import torchaudio  # type: ignore
    from torchaudio.functional import forced_align, merge_tokens  # type: ignore

    vocals_path = Path(request["vocals_path"])
    stanzas: list[dict] = list(request.get("stanzas", ()))
    requested_device = str(request.get("device", "auto"))

    device = _select_device(requested_device, torch)
    wav = _decode_audio_ffmpeg(vocals_path, sample_rate=SAMPLE_RATE)

    bundle = torchaudio.pipelines.MMS_FA
    model = bundle.get_model(with_star=False).to(device)
    model.eval()
    char_to_id = bundle.get_dict(star=None)

    emissions, frame_dur_s = _compute_chunked_emissions(wav, model, device, torch)
    n_frames = int(emissions.shape[0])
    segments = _detect_vocal_segments(wav, n_frames, frame_dur_s)

    if not stanzas or not segments:
        return {"device_used": device, "spans": [], "syllables": []}

    n_seg = len(segments)
    n_st = len(stanzas)
    stanzas_by_source: dict[int, dict] = {}
    source_idx_list: list[int] = []
    for i, st in enumerate(stanzas):
        src_idx = int(st.get("source_idx", i))
        stanzas_by_source[src_idx] = st
        source_idx_list.append(src_idx)
    stanza_targets = [_build_stanza_char_targets(st, char_to_id)[0] for st in stanzas]

    seg_scores = np.full((n_seg, n_st), -10.0, dtype=np.float64)
    lrc_bonus = np.zeros((n_seg, n_st), dtype=np.float64)

    for i, (sf, ef) in enumerate(segments):
        seg_lp = emissions[sf:ef]
        seg_mid_s = 0.5 * (sf + ef) * frame_dur_s
        for k in range(n_st):
            seg_scores[i, k] = _score_segment_stanza(seg_lp, stanza_targets[k], torch, forced_align)
            lrc_s = stanzas[k].get("lrc_start_s")
            if lrc_s is not None:
                dist = abs(seg_mid_s - float(lrc_s))
                lrc_bonus[i, k] = max(0.0, 0.5 - 0.02 * dist)

    discovered = discover_stanzas_semi_markov(
        seg_scores,
        n_stanzas=n_st,
        lrc_bonus=lrc_bonus,
    )

    out_spans: list[dict] = []
    out_syllables: list[dict] = []
    for span_idx, sp in enumerate(discovered):
        seg_a = int(sp["seg_start"])
        seg_b = int(sp["seg_end"])
        start_f = segments[seg_a][0]
        end_f = segments[seg_b - 1][1]
        raw_st_idx = sp["stanza_idx"]
        src_st_idx = source_idx_list[int(raw_st_idx)] if raw_st_idx is not None else None
        out_spans.append(
            {
                **sp,
                "span_idx": span_idx,
                "stanza_idx": src_st_idx,
                "start_s": round(start_f * frame_dur_s, 4),
                "end_s": round(end_f * frame_dur_s, 4),
            }
        )
        if src_st_idx is None:
            continue
        span_lp = emissions[start_f:end_f]
        out_syllables.extend(
            _align_span_syllables(
                span_lp=span_lp,
                span_start_frame=start_f,
                frame_dur_s=frame_dur_s,
                span_idx=span_idx,
                stanza_idx=src_st_idx,
                stanza=stanzas_by_source[src_st_idx],
                char_to_id=char_to_id,
                torch_mod=torch,
                forced_align_fn=forced_align,
                merge_tokens_fn=merge_tokens,
            )
        )

    return {
        "device_used": device,
        "spans": out_spans,
        "syllables": out_syllables,
    }


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chunked MMS_FA forced alignment worker")
    parser.add_argument("--request", required=True, help="Path to input request JSON")
    parser.add_argument("--response", required=True, help="Path to output response JSON")
    args = parser.parse_args(argv)

    req_path = Path(args.request)
    resp_path = Path(args.response)
    request = json.loads(req_path.read_text(encoding="utf-8"))
    result = run_worker_request(request)
    _atomic_write_json(resp_path, result)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
