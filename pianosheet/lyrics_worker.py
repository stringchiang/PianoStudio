"""Subprocess worker running chunked MMS_FA forced alignment inside `.venv-lyrics`.

Decodes audio via `ffmpeg` + `soundfile` (never `torchaudio.load` on MP3),
runs `MMS_FA` (with star wildcard) in 30 s overlapping windows (5 s overlap,
discarding 2.5 s inner borders) stitched via `stitch_chunk_emissions`, and
performs Two-Pass Star-Wildcard Forced Alignment:
  - Pass 1: Joint monotone stanza-boundary star alignment across full song.
  - Pass 2: Iterative omitted-repeat recovery on unclaimed vocal gaps.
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

from pianosheet.common import (
    detect_torch_device,
    get_ffmpeg_exe,
    subprocess_text_kwargs,
)
from pianosheet.lyrics_dp import stitch_chunk_emissions
from pianosheet.lyrics_parse import MMS_FA_LABELS, parse_lyrics_input, tokenize_line_runs

SAMPLE_RATE = 16000
CHUNK_SECONDS = 30.0
OVERLAP_SECONDS = 5.0

WEAK_STANZA_CONF = 0.16
WEAK_STANZA_GAP_S = 15.0
REPEAT_MIN_CONF = 0.18
MIN_UNCLAIMED_GAP_S = 8.0
MIN_UNCLAIMED_ACTIVE_S = 4.0
MIN_UNMATCHED_GAP_S = 6.0


def _decode_audio_ffmpeg(audio_path: Path, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Decode arbitrary audio (including MP3) to mono float32 WAV via ffmpeg + soundfile."""
    import soundfile as sf  # type: ignore

    if not audio_path.is_file():
        raise FileNotFoundError(f"Vocal audio file not found: {audio_path}")

    with tempfile.TemporaryDirectory(prefix="ps_lyrics_wav_") as tmp_dir:
        tmp_wav = Path(tmp_dir) / "vocals_16k.wav"
        cmd = [
            get_ffmpeg_exe(),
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
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, **subprocess_text_kwargs())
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
    return detect_torch_device(requested, torch_mod=torch_mod)


def _compute_chunked_emissions(
    wav: np.ndarray,
    model,
    device: str,
    torch_mod,
    vocab_size: int = len(MMS_FA_LABELS),
) -> tuple[np.ndarray, float]:
    """Run MMS_FA acoustic model in 30 s windows with 5 s overlap and stitch log-probs."""
    n_samples = int(wav.shape[0])
    total_dur_s = n_samples / float(SAMPLE_RATE)
    if n_samples == 0:
        return np.zeros((0, vocab_size), dtype=np.float32), 0.02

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


def _compute_frame_rms(wav: np.ndarray, n_frames: int, frame_dur_s: float) -> np.ndarray:
    """Compute per-emission-frame RMS energy."""
    if n_frames <= 0 or wav.size == 0:
        return np.zeros(max(0, n_frames), dtype=np.float32)
    hop = max(1, int(round(frame_dur_s * SAMPLE_RATE)))
    rms = np.zeros(n_frames, dtype=np.float32)
    for i in range(n_frames):
        s = i * hop
        e = min(wav.shape[0], s + hop)
        if e > s:
            block = wav[s:e]
            rms[i] = float(np.sqrt(np.mean(block * block)))
    return rms


def _find_unclaimed_vocal_gaps(
    claimed_spans: list[tuple[int, int]],
    n_frames: int,
    frame_rms: np.ndarray,
    frame_dur_s: float,
    min_gap_s: float = MIN_UNCLAIMED_GAP_S,
    min_active_s: float = MIN_UNCLAIMED_ACTIVE_S,
) -> list[tuple[int, int]]:
    """Return sorted unclaimed frame intervals with sufficient duration & vocal energy."""
    if n_frames <= 0:
        return []
    peak = float(np.max(frame_rms)) if frame_rms.size else 0.0
    if peak < 1e-4:
        return []
    thresh = max(1e-4, peak * 0.08)

    # Merge overlapping claimed intervals
    ordered = sorted((max(0, s), min(n_frames, e)) for s, e in claimed_spans if e > s)
    merged: list[tuple[int, int]] = []
    for s, e in ordered:
        if not merged or s > merged[-1][1]:
            merged.append((s, e))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))

    gaps: list[tuple[int, int]] = []
    cur = 0
    for s, e in merged:
        if s > cur:
            gaps.append((cur, s))
        cur = max(cur, e)
    if cur < n_frames:
        gaps.append((cur, n_frames))

    out: list[tuple[int, int]] = []
    for ga, gb in gaps:
        dur_s = (gb - ga) * frame_dur_s
        if dur_s < min_gap_s:
            continue
        active_s = float(np.sum(frame_rms[ga:gb] >= thresh)) * frame_dur_s
        if active_s >= min_active_s:
            out.append((ga, gb))
    return out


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


def _align_single_stanza_in_window(
    window_lp: np.ndarray,
    window_start_f: int,
    frame_dur_s: float,
    targets: list[int],
    token_slices: list[tuple[int, int]],
    meta_list: list[dict],
    star_id: int,
    torch_mod,
    forced_align_fn,
    merge_tokens_fn,
) -> tuple[int, int, float, list[dict]] | None:
    """Align `[star] + stanza_targets + [star]` inside `window_lp`.

    Returns `(start_frame, end_frame, mean_conf, syllables)` or `None`.
    """
    if not targets or not meta_list:
        return None
    full_targets = [star_id] + targets + [star_id]
    if window_lp.shape[0] < len(full_targets):
        return None
    try:
        ep = torch_mod.from_numpy(window_lp).unsqueeze(0)
        tg = torch_mod.tensor([full_targets], dtype=torch_mod.int32)
        labels, scores = forced_align_fn(ep, tg, blank=0)
        spans = merge_tokens_fn(labels[0], scores[0].exp())
    except Exception:
        return None
    if len(spans) != len(full_targets):
        return None

    body = spans[1:-1]
    start_f = window_start_f + int(body[0].start)
    end_f = window_start_f + max(int(body[0].start) + 1, int(body[-1].end))
    mean_conf = float(np.mean([float(sp.score) for sp in body]))

    syllables: list[dict] = []
    for meta, (a, b) in zip(meta_list, token_slices):
        group = body[a:b]
        st_f = window_start_f + int(group[0].start)
        en_f = window_start_f + int(group[-1].end)
        conf = float(np.mean([float(sp.score) for sp in group]))
        syllables.append(
            {
                **meta,
                "start_s": round(st_f * frame_dur_s, 4),
                "end_s": round(max(st_f + 1, en_f) * frame_dur_s, 4),
                "confidence": round(max(0.0, min(1.0, conf)), 4),
            }
        )
    return start_f, end_f, round(max(0.0, min(1.0, mean_conf)), 4), syllables


def _is_plausible_duration(dur_s: float, n_tokens: int, ref_dur_s: float | None = None) -> bool:
    if dur_s <= 0.0:
        return False
    if ref_dur_s is not None and ref_dur_s > 0.5:
        ratio = dur_s / ref_dur_s
        return 0.55 <= ratio <= 1.65
    min_dur = 0.06 * max(1, n_tokens)
    max_dur = max(45.0, 2.0 * max(1, n_tokens))
    return min_dur <= dur_s <= max_dur


def _should_release_weak_stanza(
    conf: float,
    gap_from_prev_s: float,
    dur_s: float,
    n_tokens: int,
    alt_best_conf: float,
) -> bool:
    """Release a weak Pass-1 stanza when another stanza fits its window far better."""
    if conf >= WEAK_STANZA_CONF:
        return False
    suspicious = (gap_from_prev_s > WEAK_STANZA_GAP_S) or (dur_s > max(45.0, 2.5 * max(1, n_tokens)))
    if not suspicious:
        return False
    return alt_best_conf >= max(REPEAT_MIN_CONF, conf * 1.4)


_TRUE_A_SURFACES = frozenset({"阿", "啊", "呵", "腌", "吖", "锕", "あ", "ア", "ぁ", "ァ"})


def _retokenize_stanzas_from_request(request: dict) -> list[dict]:
    """Re-tokenize lyrics inside `.venv-lyrics` where pypinyin/pykakasi/pyphen live."""
    raw_text = request.get("raw_text")
    source_format = str(request.get("source_format", "paste"))
    language_hint = str(request.get("language_hint", "auto"))
    bilingual_mode = str(request.get("bilingual_mode", "auto"))

    if isinstance(raw_text, str) and raw_text.strip():
        parsed_stanzas = parse_lyrics_input(
            raw_text,
            source_format=source_format,
            language_hint=language_hint,
            bilingual_mode=bilingual_mode,
        )
        if parsed_stanzas:
            rebuilt: list[dict] = []
            for st in parsed_stanzas:
                lines_out: list[dict] = []
                for l_idx, ln in enumerate(st.lines):
                    lines_out.append(
                        {
                            "id": f"ln_{st.source_idx}_{l_idx}",
                            "text": ln.text,
                            "lrc_start_s": ln.lrc_start_s,
                            "tokens": [
                                {
                                    "surface": t.surface,
                                    "align_token": t.align_token,
                                    "syllabic": t.syllabic,
                                    "lang": t.lang,
                                }
                                for t in ln.tokens
                            ],
                        }
                    )
                rebuilt.append(
                    {
                        "source_idx": st.source_idx,
                        "label": st.label,
                        "lrc_start_s": st.lrc_start_s,
                        "explicit_repeat": st.explicit_repeat,
                        "lines": lines_out,
                    }
                )
            return rebuilt

    # Defense-in-depth fallback when raw_text is absent (legacy requests)
    stanzas = [dict(st) for st in request.get("stanzas", ())]
    for st in stanzas:
        new_lines: list[dict] = []
        for ln in st.get("lines", ()):
            new_ln = dict(ln)
            text = str(new_ln.get("text", "") or "")
            toks = list(new_ln.get("tokens", ()))
            needs_retok = bool(text.strip()) and any(
                str(t.get("lang", "")) in ("zh", "ja")
                and str(t.get("align_token", "")) == "a"
                and str(t.get("surface", "")) not in _TRUE_A_SURFACES
                for t in toks
            )
            if needs_retok:
                rep = tokenize_line_runs(text, language_hint=language_hint)
                if rep:
                    new_ln["tokens"] = [
                        {
                            "surface": t.surface,
                            "align_token": t.align_token,
                            "syllabic": t.syllabic,
                            "lang": t.lang,
                        }
                        for t in rep
                    ]
            new_lines.append(new_ln)
        st["lines"] = new_lines
    return stanzas


def run_worker_request(request: dict) -> dict:
    """Execute Two-Pass Star-Wildcard chunked MMS_FA alignment."""
    import torch  # type: ignore
    import torchaudio  # type: ignore
    from torchaudio.functional import forced_align, merge_tokens  # type: ignore

    vocals_path = Path(request["vocals_path"])
    stanzas: list[dict] = _retokenize_stanzas_from_request(request)
    requested_device = str(request.get("device", "auto"))

    device = _select_device(requested_device, torch)
    wav = _decode_audio_ffmpeg(vocals_path, sample_rate=SAMPLE_RATE)

    bundle = torchaudio.pipelines.MMS_FA
    model = bundle.get_model(with_star=True).to(device)
    model.eval()
    char_to_id = bundle.get_dict(star="*")
    star_id = char_to_id["*"]
    vocab_size = len(char_to_id)

    emissions, frame_dur_s = _compute_chunked_emissions(
        wav, model, device, torch, vocab_size=vocab_size
    )
    n_frames = int(emissions.shape[0])
    if not stanzas or n_frames == 0:
        return {"device_used": device, "spans": [], "syllables": []}

    frame_rms = _compute_frame_rms(wav, n_frames, frame_dur_s)

    # Pre-compile per-stanza char targets keyed by positional index
    stanza_data: list[dict] = []
    for i, st in enumerate(stanzas):
        src_idx = int(st.get("source_idx", i))
        targets, token_slices, meta_list = _build_stanza_char_targets(st, char_to_id)
        if not targets or not meta_list:
            continue
        stanza_data.append(
            {
                "src_idx": src_idx,
                "stanza": st,
                "targets": targets,
                "token_slices": token_slices,
                "meta_list": meta_list,
                "n_tokens": len(meta_list),
            }
        )

    if not stanza_data:
        return {"device_used": device, "spans": [], "syllables": []}

    # --- Pass 1: Joint Monotone Stanza-Boundary Star Alignment ---
    joint_targets: list[int] = [star_id]
    stanza_target_slices: list[tuple[int, int]] = []
    for sd in stanza_data:
        base = len(joint_targets)
        joint_targets.extend(sd["targets"])
        stanza_target_slices.append((base, len(joint_targets)))
        joint_targets.append(star_id)

    accepted_spans: list[dict] = []
    ref_durs: dict[int, float] = {}  # src_idx -> confident Pass-1 duration_s

    if n_frames >= len(joint_targets):
        ep = torch.from_numpy(emissions).unsqueeze(0)
        tg = torch.tensor([joint_targets], dtype=torch.int32)
        labels, scores = forced_align(ep, tg, blank=0)
        all_merged = merge_tokens(labels[0], scores[0].exp())

        if len(all_merged) == len(joint_targets):
            pass1_candidates: list[dict] = []
            prev_end_s = 0.0
            for sd, (sa, sb) in zip(stanza_data, stanza_target_slices):
                body = all_merged[sa:sb]
                st_f = int(body[0].start)
                en_f = max(st_f + 1, int(body[-1].end))
                conf = float(np.mean([float(sp.score) for sp in body]))
                st_s = st_f * frame_dur_s
                en_s = en_f * frame_dur_s
                gap_s = max(0.0, st_s - prev_end_s)
                prev_end_s = en_s

                sylls: list[dict] = []
                for meta, (ta, tb) in zip(sd["meta_list"], sd["token_slices"]):
                    group = body[ta:tb]
                    gs_f = int(group[0].start)
                    ge_f = max(gs_f + 1, int(group[-1].end))
                    gconf = float(np.mean([float(sp.score) for sp in group]))
                    sylls.append(
                        {
                            **meta,
                            "start_s": round(gs_f * frame_dur_s, 4),
                            "end_s": round(ge_f * frame_dur_s, 4),
                            "confidence": round(max(0.0, min(1.0, gconf)), 4),
                        }
                    )
                pass1_candidates.append(
                    {
                        "sd": sd,
                        "start_f": st_f,
                        "end_f": en_f,
                        "dur_s": en_s - st_s,
                        "gap_from_prev_s": gap_s,
                        "conf": round(max(0.0, min(1.0, conf)), 4),
                        "syllables": sylls,
                    }
                )

            # Weak / far-jumped stanza guard: release so Pass 2 can place the true repeat
            for cand in pass1_candidates:
                sd = cand["sd"]
                alt_best_conf = 0.0
                if cand["conf"] < WEAK_STANZA_CONF and (
                    cand["gap_from_prev_s"] > WEAK_STANZA_GAP_S
                    or cand["dur_s"] > max(45.0, 2.5 * max(1, sd["n_tokens"]))
                ):
                    pad_f = int(round(10.0 / frame_dur_s))
                    w_a = max(0, cand["start_f"] - pad_f)
                    w_b = min(n_frames, cand["end_f"] + pad_f)
                    win_lp = emissions[w_a:w_b]
                    for other in stanza_data:
                        if other["src_idx"] == sd["src_idx"]:
                            continue
                        res = _align_single_stanza_in_window(
                            win_lp, w_a, frame_dur_s,
                            other["targets"], other["token_slices"], other["meta_list"],
                            star_id, torch, forced_align, merge_tokens,
                        )
                        if res is None:
                            continue
                        o_sf, o_ef, o_conf, _ = res
                        o_dur = (o_ef - o_sf) * frame_dur_s
                        if _is_plausible_duration(o_dur, other["n_tokens"]):
                            if o_conf > alt_best_conf:
                                alt_best_conf = o_conf

                if _should_release_weak_stanza(
                    cand["conf"], cand["gap_from_prev_s"], cand["dur_s"], sd["n_tokens"], alt_best_conf
                ):
                    continue

                accepted_spans.append(
                    {
                        "src_idx": sd["src_idx"],
                        "start_f": cand["start_f"],
                        "end_f": cand["end_f"],
                        "score": cand["conf"],
                        "is_auto_repeat": False,
                        "is_unmatched": False,
                        "syllables": cand["syllables"],
                    }
                )
                if cand["conf"] >= REPEAT_MIN_CONF:
                    ref_durs[sd["src_idx"]] = cand["dur_s"]

    # --- Pass 2: Iterative Omitted-Repeat Recovery on Unclaimed Vocal Gaps ---
    matched_src_idxs = {sp["src_idx"] for sp in accepted_spans if sp["src_idx"] is not None}
    max_iters = 16
    for _ in range(max_iters):
        claimed = [(sp["start_f"], sp["end_f"]) for sp in accepted_spans]
        gaps = _find_unclaimed_vocal_gaps(claimed, n_frames, frame_rms, frame_dur_s)
        if not gaps:
            break

        placed_any = False
        for ga, gb in gaps:
            gap_lp = emissions[ga:gb]
            best_choice: tuple[float, int, int, int, list[dict]] | None = None
            for sd in stanza_data:
                res = _align_single_stanza_in_window(
                    gap_lp, ga, frame_dur_s,
                    sd["targets"], sd["token_slices"], sd["meta_list"],
                    star_id, torch, forced_align, merge_tokens,
                )
                if res is None:
                    continue
                c_sf, c_ef, c_conf, c_sylls = res
                c_dur = (c_ef - c_sf) * frame_dur_s
                if c_conf < REPEAT_MIN_CONF:
                    continue
                if not _is_plausible_duration(c_dur, sd["n_tokens"], ref_durs.get(sd["src_idx"])):
                    continue
                if best_choice is None or c_conf > best_choice[0]:
                    best_choice = (c_conf, sd["src_idx"], c_sf, c_ef, c_sylls)

            if best_choice is not None:
                b_conf, b_src, b_sf, b_ef, b_sylls = best_choice
                is_rep = b_src in matched_src_idxs
                matched_src_idxs.add(b_src)
                accepted_spans.append(
                    {
                        "src_idx": b_src,
                        "start_f": b_sf,
                        "end_f": b_ef,
                        "score": b_conf,
                        "is_auto_repeat": is_rep,
                        "is_unmatched": False,
                        "syllables": b_sylls,
                    }
                )
                if b_src not in ref_durs:
                    ref_durs[b_src] = (b_ef - b_sf) * frame_dur_s
                placed_any = True
                break  # Recompute gaps after placing one span
        if not placed_any:
            break

    # Emit UNMATCHED spans for remaining substantial vocal gaps
    claimed_final = [(sp["start_f"], sp["end_f"]) for sp in accepted_spans]
    leftover_gaps = _find_unclaimed_vocal_gaps(
        claimed_final,
        n_frames,
        frame_rms,
        frame_dur_s,
        min_gap_s=MIN_UNMATCHED_GAP_S,
        min_active_s=MIN_UNCLAIMED_ACTIVE_S,
    )
    for ga, gb in leftover_gaps:
        accepted_spans.append(
            {
                "src_idx": None,
                "start_f": ga,
                "end_f": gb,
                "score": 0.0,
                "is_auto_repeat": False,
                "is_unmatched": True,
                "syllables": [],
            }
        )

    # Sort chronologically and assign sequential span_idx
    accepted_spans.sort(key=lambda sp: (sp["start_f"], sp["end_f"]))

    out_spans: list[dict] = []
    out_syllables: list[dict] = []
    for span_idx, sp in enumerate(accepted_spans):
        src_idx = sp["src_idx"]
        out_spans.append(
            {
                "span_idx": span_idx,
                "stanza_idx": src_idx,
                "seg_start": sp["start_f"],
                "seg_end": sp["end_f"],
                "start_s": round(sp["start_f"] * frame_dur_s, 4),
                "end_s": round(sp["end_f"] * frame_dur_s, 4),
                "score": sp["score"],
                "is_auto_repeat": bool(sp["is_auto_repeat"]),
                "is_unmatched": bool(sp["is_unmatched"]),
            }
        )
        for syl in sp["syllables"]:
            out_syllables.append(
                {
                    **syl,
                    "span_idx": span_idx,
                    "stanza_idx": src_idx,
                }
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
    sys.exit(main())
